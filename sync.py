import logging
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Set, Tuple

from sqlalchemy import delete, func, select

import amocrm
from abstract_customer import (
    apply_redirects,
    bulk_insert_ignore,
    bulk_upsert,
    company_values,
    contact_values,
    customer_values,
    embedded_entities,
    existing_abstracts,
    field_value,
    find_login_groups,
    insert_abstracts,
    lead_values,
    map_crm_ids_to_internal,
    resolve,
    union,
)
from amocrm import COMPANIES, CONTACTS, Customer, Lead
from models import (
    AbstractCustomer,
    AbstractCustomerCompany,
    AbstractCustomerContact,
    CrmCompany,
    CrmContact,
    CrmCustomer,
    CrmLead,
    db,
)

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 2_000

CUSTOMER_UPDATE_COLUMNS = (
    "abstract_customer_id",
    "login",
    "name",
    "billing_type",
    "is_robot",
    "is_nds",
    "system",
    "host",
    "api_value",
)
LEAD_UPDATE_COLUMNS = ("abstract_customer_id", "login", "name", "api_value")
CONTACT_UPDATE_COLUMNS = ("name", "phone", "api_value")
COMPANY_UPDATE_COLUMNS = ("name", "inn", "api_value")

SKIP_CUSTOMER_STATUS = 111349
SKIP_LEAD_STATUS = 143


class SeenEntities:
    __slots__ = ("customers", "leads", "contacts", "companies")

    def __init__(self) -> None:
        self.customers: Set[int] = set()
        self.leads: Set[int] = set()
        self.contacts: Set[int] = set()
        self.companies: Set[int] = set()


def collect_leads_customers(
    is_full: bool = True,
    *,
    fetcher: Optional[Callable[..., Iterator[Any]]] = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    fetch = fetcher or amocrm.amocrm_get
    session = db.session
    seen = SeenEntities()
    redirect: Dict[int, int] = {}

    try:
        _sync_customers(session, fetch, is_full, batch_size, seen, redirect)
        _sync_leads(session, fetch, is_full, batch_size, seen, redirect)

        merged = apply_redirects(session, redirect)
        if merged:
            logger.info("Merged away %d duplicate buyer profile(s)", merged)

        if is_full:
            _cleanup(session, seen)

        session.commit()
    except Exception:
        session.rollback()
        logger.exception("CRM synchronization failed; cleanup was not started")
        raise

    logger.info(
        "CRM synchronization finished: customers=%d, leads=%d, contacts=%d, companies=%d",
        len(seen.customers),
        len(seen.leads),
        len(seen.contacts),
        len(seen.companies),
    )


def _sync_customers(
    session,
    fetch: Callable[..., Iterator[Any]],
    is_full: bool,
    batch_size: int,
    seen: SeenEntities,
    redirect: Dict[int, int],
) -> None:
    processed = 0
    for batch in _batched(fetch(Customer, _with=f"{COMPANIES},{CONTACTS}"), batch_size):
        pending: List[Tuple[Customer, str, List[dict], List[dict]]] = []

        for customer in batch:
            if customer.id is None:
                raise ValueError(f"Customer without CRM id in the export: {customer!r}")
            if not is_full and customer.status_id == SKIP_CUSTOMER_STATUS:
                continue

            contacts = embedded_entities(customer, "contacts")
            companies = embedded_entities(customer, "companies")

            seen.customers.add(customer.id)
            seen.contacts.update(item["id"] for item in contacts)
            seen.companies.update(item["id"] for item in companies)

            login = field_value(customer, "Логин")
            if not login:
                continue

            pending.append((customer, login, contacts, companies))

        if not pending:
            continue

        existing = existing_abstracts(
            session, CrmCustomer, [item[0].id for item in pending], redirect
        )

        missing = [item for item in pending if item[0].id not in existing]
        login_groups = (
            find_login_groups(session, CrmLead, [item[1] for item in missing], redirect)
            if missing
            else {}
        )

        targets: List[Optional[int]] = []
        new_count = 0
        for customer, login, _, _ in pending:
            target = existing.get(customer.id)
            if target is None:
                target = _login_match(login_groups, login, redirect)
            if target is None:
                new_count += 1
                targets.append(None)
            else:
                targets.append(resolve(redirect, target))

        new_ids = iter(insert_abstracts(session, new_count))
        final_targets = [
            resolve(redirect, next(new_ids)) if target is None else target
            for target in targets
        ]

        rows = []
        for (customer, _, _, _), target in zip(pending, final_targets):
            row = customer_values(customer)
            row["abstract_customer_id"] = target
            rows.append(row)

        bulk_upsert(
            session,
            CrmCustomer,
            rows,
            ["crm_id"],
            CUSTOMER_UPDATE_COLUMNS,
            extra_set={"updated_at": func.now()},
        )
        _persist_embedded(
            session,
            [
                (target, contacts, companies)
                for (_, _, contacts, companies), target in zip(pending, final_targets)
            ],
        )
        processed += len(pending)

    logger.info("Customers synchronized: %d", processed)


def _sync_leads(
    session,
    fetch: Callable[..., Iterator[Any]],
    is_full: bool,
    batch_size: int,
    seen: SeenEntities,
    redirect: Dict[int, int],
) -> None:
    processed = 0
    for batch in _batched(fetch(Lead, _with=f"{CONTACTS}"), batch_size):
        pending: List[Tuple[Lead, Optional[str], List[dict], List[dict]]] = []

        for lead in batch:
            if lead.id is None:
                raise ValueError(f"Lead without CRM id in the export: {lead!r}")
            if not is_full and lead.status_id == SKIP_LEAD_STATUS:
                continue

            contacts = embedded_entities(lead, "contacts")
            companies = embedded_entities(lead, "companies")

            seen.leads.add(lead.id)
            seen.contacts.update(item["id"] for item in contacts)
            seen.companies.update(item["id"] for item in companies)

            pending.append((lead, field_value(lead, "Логин"), contacts, companies))

        if not pending:
            continue

        existing = existing_abstracts(
            session, CrmLead, [item[0].id for item in pending], redirect
        )
        logins = [item[1] for item in pending if item[1]]
        login_groups = (
            find_login_groups(session, CrmCustomer, logins, redirect) if logins else {}
        )

        targets: List[Optional[int]] = []
        new_count = 0
        for lead, login, _, _ in pending:
            by_deal = existing.get(lead.id)
            by_login = _login_match(login_groups, login, redirect) if login else None

            if by_deal is not None:
                by_deal = resolve(redirect, by_deal)
            if by_login is not None:
                by_login = resolve(redirect, by_login)

            if by_deal is not None and by_login is not None and by_deal != by_login:
                target = union(redirect, by_login, by_deal)
            elif by_deal is not None:
                target = by_deal
            elif by_login is not None:
                target = by_login
            else:
                target = None
                new_count += 1

            targets.append(target)

        new_ids = iter(insert_abstracts(session, new_count))
        final_targets = [
            resolve(redirect, next(new_ids)) if target is None else resolve(redirect, target)
            for target in targets
        ]

        rows = []
        for (lead, _, _, _), target in zip(pending, final_targets):
            row = lead_values(lead)
            row["abstract_customer_id"] = target
            rows.append(row)

        bulk_upsert(
            session,
            CrmLead,
            rows,
            ["crm_id"],
            LEAD_UPDATE_COLUMNS,
            extra_set={"updated_at": func.now()},
        )
        _persist_embedded(
            session,
            [
                (target, contacts, companies)
                for (_, _, contacts, companies), target in zip(pending, final_targets)
            ],
        )
        processed += len(pending)

    logger.info("Leads synchronized: %d", processed)


def _persist_embedded(
    session,
    items: Iterable[Tuple[int, List[dict], List[dict]]],
) -> None:
    contact_rows: Dict[int, Dict[str, Any]] = {}
    company_rows: Dict[int, Dict[str, Any]] = {}
    contact_links: Set[Tuple[int, int]] = set()
    company_links: Set[Tuple[int, int]] = set()

    for target, contacts, companies in items:
        for contact in contacts:
            contact_rows[contact["id"]] = contact_values(contact)
            contact_links.add((target, contact["id"]))
        for company in companies:
            company_rows[company["id"]] = company_values(company)
            company_links.add((target, company["id"]))

    if contact_rows:
        bulk_upsert(
            session,
            CrmContact,
            list(contact_rows.values()),
            ["crm_id"],
            CONTACT_UPDATE_COLUMNS,
            extra_set={"updated_at": func.now()},
        )
        internal_ids = map_crm_ids_to_internal(session, CrmContact, contact_rows)
        bulk_insert_ignore(
            session,
            AbstractCustomerContact,
            [
                {"abstract_customer_id": target, "contact_id": internal_ids[crm_id]}
                for target, crm_id in contact_links
                if crm_id in internal_ids
            ],
            ["abstract_customer_id", "contact_id"],
        )

    if company_rows:
        bulk_upsert(
            session,
            CrmCompany,
            list(company_rows.values()),
            ["crm_id"],
            COMPANY_UPDATE_COLUMNS,
            extra_set={"updated_at": func.now()},
        )
        internal_ids = map_crm_ids_to_internal(session, CrmCompany, company_rows)
        bulk_insert_ignore(
            session,
            AbstractCustomerCompany,
            [
                {"abstract_customer_id": target, "company_id": internal_ids[crm_id]}
                for target, crm_id in company_links
                if crm_id in internal_ids
            ],
            ["abstract_customer_id", "company_id"],
        )


def _cleanup(session, seen: SeenEntities) -> None:
    deleted_customers = _delete_missing(session, CrmCustomer, seen.customers)
    deleted_leads = _delete_missing(session, CrmLead, seen.leads)
    deleted_contacts = _delete_missing(session, CrmContact, seen.contacts)
    deleted_companies = _delete_missing(session, CrmCompany, seen.companies)

    for model in (CrmCustomer, CrmLead, CrmContact, CrmCompany):
        session.execute(delete(model).where(model.name.ilike("%удалить%")))

    contact_exists = (
        select(CrmContact.id)
        .where(CrmContact.id == AbstractCustomerContact.contact_id)
        .exists()
    )
    session.execute(delete(AbstractCustomerContact).where(~contact_exists))

    company_exists = (
        select(CrmCompany.id)
        .where(CrmCompany.id == AbstractCustomerCompany.company_id)
        .exists()
    )
    session.execute(delete(AbstractCustomerCompany).where(~company_exists))

    customer_exists = (
        select(CrmCustomer.id)
        .where(CrmCustomer.abstract_customer_id == AbstractCustomer.id)
        .exists()
    )
    lead_exists = (
        select(CrmLead.id)
        .where(CrmLead.abstract_customer_id == AbstractCustomer.id)
        .exists()
    )
    deleted_profiles = session.execute(
        delete(AbstractCustomer).where(~customer_exists, ~lead_exists)
    ).rowcount or 0

    profile_contact_exists = (
        select(AbstractCustomer.id)
        .where(AbstractCustomer.id == AbstractCustomerContact.abstract_customer_id)
        .exists()
    )
    session.execute(delete(AbstractCustomerContact).where(~profile_contact_exists))

    profile_company_exists = (
        select(AbstractCustomer.id)
        .where(AbstractCustomer.id == AbstractCustomerCompany.abstract_customer_id)
        .exists()
    )
    session.execute(delete(AbstractCustomerCompany).where(~profile_company_exists))

    logger.info(
        "Cleanup: customers=%d, leads=%d, contacts=%d, companies=%d, profiles=%d",
        deleted_customers,
        deleted_leads,
        deleted_contacts,
        deleted_companies,
        deleted_profiles,
    )


def _delete_missing(session, model, seen_ids: Set[int]) -> int:
    if not seen_ids:
        result = session.execute(delete(model))
    else:
        result = session.execute(delete(model).where(model.crm_id.not_in(list(seen_ids))))
    return result.rowcount or 0


def _login_match(
    groups: Dict[str, Set[int]],
    login: Optional[str],
    redirect: Dict[int, int],
) -> Optional[int]:
    if not login:
        return None
    abstract_ids = groups.get(login)
    if not abstract_ids:
        return None
    resolved = {resolve(redirect, abstract_id) for abstract_id in abstract_ids}
    if len(resolved) != 1:
        return None
    return next(iter(resolved))


def _batched(iterable: Iterable[Any], size: int) -> Iterator[List[Any]]:
    batch: List[Any] = []
    for item in iterable:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch
