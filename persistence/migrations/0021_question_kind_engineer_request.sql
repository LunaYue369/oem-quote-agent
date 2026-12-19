alter table questions drop constraint questions_kind_check;
alter table questions add constraint questions_kind_check check (kind in ('question', 'price_change', 'engineer_request'));
