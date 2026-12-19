alter table questions add column kind text not null default 'question' check (kind in ('question', 'price_change'));
alter table questions alter column kind drop default;
