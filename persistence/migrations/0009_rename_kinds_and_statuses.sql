alter table projects drop constraint projects_status_check;
alter table messages drop constraint messages_kind_check;
alter table messages drop constraint messages_check;
alter table messages drop constraint messages_check2;
alter table messages drop constraint messages_check3;

update projects set status = case status
    when 'ask_product' then 'wait_product'
    when 'ask_req_gaps' then 'wait_gap_reply'
    when 'await_quote_feedback' then 'wait_quote_feedback'
    else status end
where status in ('ask_product', 'ask_req_gaps', 'await_quote_feedback');

update messages set kind = case kind
    when 'product_question' then 'product_ask'
    when 'req_questions' then 'gap_ask'
    when 'req_reply' then 'gap_reply'
    when 'question_answer' then 'answer_before_quote'
    when 'clarify_feedback_answer' then 'answer_after_quote'
    else kind end
where kind in ('product_question', 'req_questions', 'req_reply', 'question_answer', 'clarify_feedback_answer');

alter table projects add constraint projects_status_check check (status in (
    'new', 'wait_product', 'wait_gap_reply', 'wait_quote_feedback', 'accepted', 'final', 'ended'
));

alter table messages add constraint messages_kind_check check (kind in (
    'first_message', 'product_reply', 'gap_reply', 'quote_feedback',
    'product_ask', 'gap_ask', 'quote', 'answer_after_quote', 'answer_before_quote', 'confirm_accept', 'goodbye'
));

alter table messages add constraint messages_customer_kinds_check
    check ((speaker = 'customer') = (kind in ('first_message', 'product_reply', 'gap_reply', 'quote_feedback')));

alter table messages add constraint messages_ask_round_kinds_check
    check ((ask_round is not null) = (kind in ('product_ask', 'product_reply', 'gap_ask', 'gap_reply')));

alter table messages add constraint messages_quote_id_kinds_check
    check ((quote_id is not null) = (kind in ('quote', 'quote_feedback', 'answer_after_quote', 'confirm_accept')));
