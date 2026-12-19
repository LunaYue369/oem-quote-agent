alter table messages drop constraint messages_speaker_check;
alter table messages add constraint messages_speaker_check check (speaker in ('customer', 'user', 'ai'));

alter table messages drop constraint messages_customer_kinds_check;
alter table messages add constraint messages_customer_kinds_check
    check ((speaker in ('customer', 'user')) = (kind in ('first_message', 'product_reply', 'gap_reply', 'quote_feedback')));

alter table messages drop constraint messages_check1;
alter table messages add constraint messages_user_id_said_check check (speaker in ('customer', 'user') or user_id is null);

alter table projects add column run_reply jsonb;
update projects set run_reply = jsonb_build_object('customer', run_text, 'user', '') where run_text is not null;
alter table projects drop column run_text;
