create table questions (
    id          uuid primary key default gen_random_uuid(),
    project_id  uuid not null references projects(id) on delete cascade,
    message_id  uuid not null references messages(id) on delete cascade,
    position    int not null check (position >= 1),
    asked_by    text not null check (asked_by in ('customer', 'user')),
    text        text not null check (btrim(text) <> ''),
    answer      text not null,
    handoff     boolean not null,
    quote_id    uuid references quotes(id) on delete cascade,
    created_at  timestamptz not null default now(),
    unique (message_id, position)
);
create index questions_project_id_idx on questions (project_id);

alter table quote_feedbacks drop column question;
