alter table projects add column run_id uuid;
alter table projects add column run_text text;
alter table projects add column retry_count integer not null default 0;
