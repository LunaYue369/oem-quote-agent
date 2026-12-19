alter table projects add column title text not null check (title = btrim(title) and title <> '');

alter table organizations add constraint organizations_name_trimmed check (name = btrim(name) and name <> '');

create unique index organizations_name_lower_key on organizations (lower(name));
