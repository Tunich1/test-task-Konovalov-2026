from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    MetaData,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

naming_convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
db = SQLAlchemy(metadata=MetaData(naming_convention=naming_convention))

BigInt = BigInteger().with_variant(Integer, "sqlite")
Json = JSON().with_variant(JSONB, "postgresql")


class AbstractCustomer(db.Model):
    __tablename__ = "abstract_customer"

    id = Column(BigInt, primary_key=True, autoincrement=True)
    send_methods = Column(Json)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class CrmCustomer(db.Model):
    __tablename__ = "crm_customer"

    id = Column(BigInt, primary_key=True, autoincrement=True)
    abstract_customer_id = Column(
        BigInteger,
        ForeignKey("abstract_customer.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    crm_id = Column(BigInteger, nullable=False, unique=True)
    login = Column(Text, index=True)
    name = Column(Text, index=True)
    billing_type = Column(Text)
    is_robot = Column(Boolean)
    is_nds = Column(Boolean)
    system = Column(Text)
    host = Column(Text)
    api_value = Column(Json)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now())


class CrmLead(db.Model):
    __tablename__ = "crm_lead"

    id = Column(BigInt, primary_key=True, autoincrement=True)
    abstract_customer_id = Column(
        BigInteger,
        ForeignKey("abstract_customer.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    crm_id = Column(BigInteger, nullable=False, unique=True)
    login = Column(Text, index=True)
    name = Column(Text, index=True)
    api_value = Column(Json)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now())


class CrmContact(db.Model):
    __tablename__ = "crm_contact"

    id = Column(BigInt, primary_key=True, autoincrement=True)
    crm_id = Column(BigInteger, nullable=False, unique=True)
    name = Column(Text, index=True)
    phone = Column(Text)
    api_value = Column(Json)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now())


class CrmCompany(db.Model):
    __tablename__ = "crm_company"

    id = Column(BigInt, primary_key=True, autoincrement=True)
    crm_id = Column(BigInteger, nullable=False, unique=True)
    name = Column(Text, index=True)
    inn = Column(Text)
    api_value = Column(Json)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now())


class AbstractCustomerContact(db.Model):
    __tablename__ = "abstract_customer_contact"

    abstract_customer_id = Column(
        BigInteger,
        ForeignKey("abstract_customer.id", ondelete="CASCADE"),
        primary_key=True,
    )
    contact_id = Column(
        BigInteger,
        ForeignKey("crm_contact.id", ondelete="CASCADE"),
        primary_key=True,
    )
    __table_args__ = (
        Index("ix_abstract_customer_contact_contact_id", "contact_id"),
    )


class AbstractCustomerCompany(db.Model):
    __tablename__ = "abstract_customer_company"

    abstract_customer_id = Column(
        BigInteger,
        ForeignKey("abstract_customer.id", ondelete="CASCADE"),
        primary_key=True,
    )
    company_id = Column(
        BigInteger,
        ForeignKey("crm_company.id", ondelete="CASCADE"),
        primary_key=True,
    )
    __table_args__ = (
        Index("ix_abstract_customer_company_company_id", "company_id"),
    )
