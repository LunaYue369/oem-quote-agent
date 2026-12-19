alter table projects drop constraint projects_status_check;

update projects set status = 'ended' where status = 'final';

alter table projects add constraint projects_status_check check (status in (
    'new', 'wait_product', 'wait_gap_reply', 'wait_quote_feedback', 'accepted', 'ended'
));

alter table quotes drop column is_final;
