import logging
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from amocrm import Customer, Lead
from models import (
    AbstractCustomer,
    AbstractCustomerCompany,
    AbstractCustomerContact,
    CrmCustomer,
    CrmLead,
)

logger = logging.getLogger(__name__)


def field_value(entity: Any, field_name: str) -> Optional[Any]:
    getter = getattr(entity, "get_field", None)
    if getter is not None:
        return getter(field_name)
    return ((getattr(entity, "custom_fields_values", None) or {}).get(field_name) or {}).get("value")


def customer_values(customer: Customer) -> Dict[str, Any]:
    custom = customer.custom_fields_values or {}
    return {
        "crm_id": customer.id,
        "login": field_value(customer, "Логин"),
        "name": customer.name,
        "billing_type": (custom.get("Вид оплаты") or {}).get("value"),
        "is_robot": bool(custom.get("Робот")),
        "is_nds": bool(custom.get("Оплата с НДС")),
        "system": (custom.get("Система") or {}).get("value"),
        "host": (custom.get("Хост") or {}).get("value"),
        "api_value": customer.as_dict(),
    }


def lead_values(lead: Lead) -> Dict[str, Any]:
    return {
        "crm_id": lead.id,
        "login": field_value(lead, "Логин"),
        "name": lead.name,
        "api_value": lead.as_dict(),
    }


def embedded_entities(entity: Any, attribute: str) -> List[dict]:
    items = getattr(entity, attribute, None) or []
    return [item for item in items if isinstance(item, dict) and item.get("id") is not None]


def contact_values(contact: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "crm_id": contact["id"],
        "name": contact.get("name"),
        "phone": contact.get("phone") or _custom_field_value(contact, "PHONE", "Телефон"),
        "api_value": dict(contact),
    }


def company_values(company: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "crm_id": company["id"],
        "name": company.get("name"),
        "inn": company.get("inn") or _custom_field_value(company, "INN", "ИНН"),
        "api_value": dict(company),
    }


def _custom_field_value(entity: Mapping[str, Any], *keys: str) -> Optional[Any]:
    for field in entity.get("custom_fields_values") or []:
        if field.get("field_code") in keys or field.get("field_name") in keys:
            values = field.get("values") or []
            if values:
                return values[0].get("value")
    return None


def _dialect(session) -> str:
    return session.get_bind().dialect.name


def bulk_upsert(
    session,
    model,
    rows: Sequence[Dict[str, Any]],
    conflict_columns: Sequence[str],
    update_columns: Sequence[str],
    extra_set: Optional[Dict[str, Any]] = None,
) -> None:
    if not rows:
        return

    dialect = _dialect(session)
    if dialect == "postgresql":
        stmt = pg_insert(model)
    elif dialect == "sqlite":
        stmt = sqlite_insert(model)
    else:
        _generic_upsert(session, model, rows, conflict_columns, update_columns)
        return

    stmt = stmt.values(list(rows))
    set_ = {column: getattr(stmt.excluded, column) for column in update_columns}
    if extra_set:
        set_.update(extra_set)
    stmt = stmt.on_conflict_do_update(index_elements=list(conflict_columns), set_=set_)
    session.execute(stmt)


def bulk_insert_ignore(
    session,
    model,
    rows: Sequence[Dict[str, Any]],
    conflict_columns: Sequence[str],
) -> None:
    if not rows:
        return

    dialect = _dialect(session)
    if dialect == "postgresql":
        stmt = pg_insert(model)
    elif dialect == "sqlite":
        stmt = sqlite_insert(model)
    else:
        for row in rows:
            try:
                with session.begin_nested():
                    session.execute(insert(model).values(**row))
            except Exception:  # pragma: no cover
                logger.debug("Ignoring duplicate association row %s", row)
        return

    stmt = stmt.values(list(rows)).on_conflict_do_nothing(index_elements=list(conflict_columns))
    session.execute(stmt)


def insert_abstracts(session, count: int) -> List[int]:
    if count <= 0:
        return []

    dialect = _dialect(session)
    if dialect in ("postgresql", "sqlite"):
        stmt = (
            insert(AbstractCustomer)
            .values([{"send_methods": None}] * count)
            .returning(AbstractCustomer.id)
        )
        return list(session.execute(stmt).scalars())

    ids: List[int] = []
    for _ in range(count):
        profile = AbstractCustomer()
        session.add(profile)
        session.flush()
        ids.append(profile.id)
    return ids


def _generic_upsert(session, model, rows, conflict_columns, update_columns) -> None:
    for row in rows:
        filters = [getattr(model, column) == row[column] for column in conflict_columns]
        existing = session.execute(select(model).where(*filters)).scalar_one_or_none()
        if existing is None:
            session.execute(insert(model).values(**row))
        else:
            values = {column: row[column] for column in update_columns}
            session.execute(update(model).where(*filters).values(**values))


def resolve(redirect: Optional[Dict[int, int]], abstract_id: Optional[int]) -> Optional[int]:
    if redirect is None or abstract_id is None:
        return abstract_id
    path: List[int] = []
    while abstract_id in redirect:
        path.append(abstract_id)
        abstract_id = redirect[abstract_id]
    for item in path:
        redirect[item] = abstract_id
    return abstract_id


def union(redirect: Dict[int, int], source: int, target: int) -> int:
    source_root = resolve(redirect, source)
    target_root = resolve(redirect, target)
    if source_root != target_root:
        redirect[source_root] = target_root
    return resolve(redirect, target_root)


def existing_abstracts(
    session,
    model,
    crm_ids: Iterable[int],
    redirect: Optional[Dict[int, int]] = None,
) -> Dict[int, int]:
    ids = list(crm_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(model.crm_id, model.abstract_customer_id).where(model.crm_id.in_(ids))
    ).all()
    return {crm_id: resolve(redirect, abstract_id) for crm_id, abstract_id in rows}


def find_login_groups(
    session,
    model,
    logins: Iterable[str],
    redirect: Optional[Dict[int, int]] = None,
) -> Dict[str, Set[int]]:
    values = [login for login in set(logins) if login]
    if not values:
        return {}

    rows = session.execute(
        select(model.login, model.abstract_customer_id).where(model.login.in_(values))
    ).all()
    grouped: Dict[str, Set[int]] = defaultdict(set)
    for login, abstract_id in rows:
        if login:
            grouped[login].add(resolve(redirect, abstract_id))
    return dict(grouped)


def map_crm_ids_to_internal(session, model, crm_ids: Iterable[int]) -> Dict[int, int]:
    ids = list(crm_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(model.crm_id, model.id).where(model.crm_id.in_(ids))
    ).all()
    return {crm_id: internal_id for crm_id, internal_id in rows}


def apply_redirects(session, redirect: Dict[int, int]) -> int:
    if not redirect:
        return 0

    groups: Dict[int, Set[int]] = defaultdict(set)
    for source in list(redirect):
        root = resolve(redirect, source)
        if root != source:
            groups[root].add(source)

    removed = 0
    for root, sources in groups.items():
        source_ids = list(sources)
        session.execute(
            update(CrmCustomer)
            .where(CrmCustomer.abstract_customer_id.in_(source_ids))
            .values(abstract_customer_id=root, updated_at=func.now())
        )
        session.execute(
            update(CrmLead)
            .where(CrmLead.abstract_customer_id.in_(source_ids))
            .values(abstract_customer_id=root, updated_at=func.now())
        )

        for association, column in (
            (AbstractCustomerContact, "contact_id"),
            (AbstractCustomerCompany, "company_id"),
        ):
            moved_ids = session.execute(
                select(getattr(association, column)).where(
                    association.abstract_customer_id.in_(source_ids)
                )
            ).scalars().all()
            if moved_ids:
                bulk_insert_ignore(
                    session,
                    association,
                    [
                        {"abstract_customer_id": root, column: item_id}
                        for item_id in set(moved_ids)
                    ],
                    ["abstract_customer_id", column],
                )
                session.execute(
                    delete(association).where(
                        association.abstract_customer_id.in_(source_ids)
                    )
                )

        result = session.execute(
            delete(AbstractCustomer).where(AbstractCustomer.id.in_(source_ids))
        )
        removed += result.rowcount or 0

    return removed
