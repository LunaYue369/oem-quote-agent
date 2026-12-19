create table organizations (
    id          uuid primary key default gen_random_uuid(),
    name        text not null,
    created_at  timestamptz not null default now()
);

create table users (
    id                  uuid primary key default gen_random_uuid(),
    email               text not null unique check (email = lower(email)),
    name                text,
    org_id              uuid references organizations(id),
    role                text not null check (role in ('customer', 'staff')),
    source              text not null check (source in ('invited', 'signed_up')),
    invited_by_user_id  uuid references users(id) on delete set null,
    created_at          timestamptz not null default now(),
    check (source = 'invited' or invited_by_user_id is null)
);

create table projects (
    id                  uuid primary key default gen_random_uuid(),
    org_id              uuid references organizations(id),
    created_by_user_id  uuid references users(id) on delete set null,
    status              text not null default 'new' check (status in (
                            'new', 'ask_product', 'ask_req_gaps', 'await_quote_feedback', 'accepted', 'final', 'ended'
                        )),
    running_since       timestamptz,
    updated_at          timestamptz not null default now(),
    created_at          timestamptz not null default now()
);

create index projects_status_updated_idx on projects (status, updated_at);

create table requirements (
    id             uuid primary key default gen_random_uuid(),
    project_id     uuid not null references projects(id) on delete cascade,
    version        int not null check (version >= 1),
    archetype_key  text not null,
    answers        jsonb not null,
    created_at     timestamptz not null default now(),
    unique (project_id, version)
);

create table quotes (
    id                   uuid primary key default gen_random_uuid(),
    project_id           uuid not null references projects(id) on delete cascade,
    version              int not null check (version >= 1),
    requirement_id       uuid not null unique references requirements(id) on delete cascade,
    supersedes_quote_id  uuid references quotes(id) on delete cascade,
    can_quote            boolean not null,
    is_final             boolean not null,
    specs_fallback       boolean not null,
    notice               text,
    final_gaps           jsonb not null,
    view                 jsonb not null,
    knowledge_version    text not null,
    accepted_options     text[] check (accepted_options is null or cardinality(accepted_options) >= 1),
    accepted_at          timestamptz,
    created_at           timestamptz not null default now(),
    unique (project_id, version),
    check ((version = 1) = (supersedes_quote_id is null)),
    check ((accepted_options is null) = (accepted_at is null))
);

create table quote_options (
    id             uuid primary key default gen_random_uuid(),
    quote_id       uuid not null references quotes(id) on delete cascade,
    key            text not null check (key ~ '^[A-Z]$'),
    position       int not null check (position >= 1),
    model          text,
    why            text not null,
    manual_reason  text,
    assumed        jsonb not null,
    defaulted      jsonb not null,
    unresolved     jsonb not null,
    open_splits    jsonb not null,
    scenarios      jsonb not null,
    created_at     timestamptz not null default now(),
    unique (quote_id, key),
    unique (quote_id, position)
);

create table messages (
    id          uuid primary key default gen_random_uuid(),
    project_id  uuid not null references projects(id) on delete cascade,
    seq         int not null check (seq >= 1),
    speaker     text not null check (speaker in ('customer', 'ai')),
    user_id     uuid references users(id) on delete set null,
    kind        text not null,
    text        text not null,
    ask_round   int check (ask_round >= 1),
    quote_id    uuid references quotes(id) on delete cascade,
    meta        jsonb not null default '{}',
    created_at  timestamptz not null default now(),
    unique (project_id, seq),
    check (kind in (
        'first_message', 'product_reply', 'req_reply', 'quote_feedback',
        'product_question', 'req_questions', 'quote', 'clarify_feedback_answer', 'confirm_accept', 'goodbye'
    )),
    check ((speaker = 'customer') = (kind in ('first_message', 'product_reply', 'req_reply', 'quote_feedback'))),
    check (speaker = 'customer' or user_id is null),
    check ((ask_round is not null) = (kind in ('product_question', 'product_reply', 'req_questions', 'req_reply'))),
    check ((quote_id is not null) = (kind in ('quote', 'quote_feedback', 'clarify_feedback_answer', 'confirm_accept')))
);

create table quote_feedbacks (
    id                 uuid primary key default gen_random_uuid(),
    project_id         uuid not null references projects(id) on delete cascade,
    message_id         uuid not null unique references messages(id) on delete cascade,
    from_quote_id      uuid not null references quotes(id) on delete cascade,
    resulted_quote_id  uuid references quotes(id) on delete cascade,
    kind               text not null check (kind in ('clarify', 'revise_requirement', 'revise_scope', 'accept', 'end')),
    question           text not null default '',
    options            text[] not null default '{}',
    failed             boolean not null default false,
    revise_round       int check (revise_round between 1 and 5),
    created_at         timestamptz not null default now(),
    check ((revise_round is not null) = (kind in ('revise_requirement', 'revise_scope'))),
    check (resulted_quote_id is null or kind in ('revise_requirement', 'revise_scope'))
);

create index quote_feedbacks_project_idx on quote_feedbacks (project_id);

