alter table drafts add column edited_subject text;
alter table drafts add column edited_body text;
update drafts set edited_at = null;
alter table drafts add constraint drafts_edited_together check (
    (edited_at is null and edited_subject is null and edited_body is null)
    or (edited_at is not null and btrim(edited_subject) <> '' and btrim(edited_body) <> '')
);
