"""The tables of M5 and M7. "if not exists": a database from before Alembic has them already."""

from typing import LiteralString

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None

TABLES: LiteralString = """
create table if not exists policies (
    number text primary key,
    insurer text not null,
    covers text not null,
    car text not null,
    valid_from date not null,
    valid_to date not null
);
create table if not exists conversations (
    id uuid primary key,
    insurer text not null,
    language text not null,
    created_at timestamptz not null default now()
);
create table if not exists claims (
    id bigint generated always as identity primary key,
    policy_number text not null references policies,
    event_date date not null,
    description text not null,
    conversation uuid not null references conversations,
    created_at timestamptz not null default now(),
    unique (policy_number, event_date)
);
create table if not exists sent_claims (
    conversation uuid primary key references conversations
);
create table if not exists originals (
    conversation uuid not null references conversations,
    placeholder text not null,
    value text not null,
    primary key (conversation, placeholder)
);
create table if not exists hand_offs (
    conversation uuid primary key references conversations,
    reason text not null,
    customer_wants text not null,
    summary text not null,
    policy_number text,
    claim_number text,
    tools text[] not null,
    failed text[] not null,
    created_at timestamptz not null default now()
);
create or replace view for_consultant as
    select hand_offs.*, coalesce(
        (select jsonb_object_agg(placeholder, value) from originals
         where originals.conversation = hand_offs.conversation), '{}') as originals
    from hand_offs;
"""


def upgrade() -> None:
    op.execute(sa.text(TABLES))
