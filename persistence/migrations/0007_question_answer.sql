alter table messages drop constraint messages_kind_check;
alter table messages add constraint messages_kind_check check (kind in (
    'first_message', 'product_reply', 'req_reply', 'quote_feedback',
    'product_question', 'req_questions', 'quote', 'clarify_feedback_answer', 'question_answer', 'confirm_accept', 'goodbye'
));

alter table quote_feedbacks drop constraint quote_feedbacks_revise_round_check;
alter table quote_feedbacks add constraint quote_feedbacks_revise_round_check check (revise_round >= 1);
