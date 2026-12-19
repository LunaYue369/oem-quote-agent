create table drafts (
    id            uuid primary key default gen_random_uuid(),
    project_id    uuid not null references projects(id) on delete cascade,
    quote_id      uuid not null references quotes(id) on delete cascade,
    language      text not null check (btrim(language) <> ''),
    instructions  text not null,
    subject       text not null check (btrim(subject) <> ''),
    body          text not null check (btrim(body) <> ''),
    sheet         jsonb not null,
    created_at    timestamptz not null default now()
);
create index drafts_project_id_idx on drafts (project_id, created_at);
