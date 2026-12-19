alter table quote_feedbacks drop constraint quote_feedbacks_kind_check;
alter table quote_feedbacks drop constraint quote_feedbacks_check;
alter table quote_feedbacks drop constraint quote_feedbacks_check1;
update quote_feedbacks set kind = 'revise' where kind in ('revise_requirement', 'revise_scope');
alter table quote_feedbacks add constraint quote_feedbacks_kind_check check (kind in ('clarify', 'revise', 'accept', 'end'));
alter table quote_feedbacks add constraint quote_feedbacks_revise_round_kind_check check ((revise_round is not null) = (kind = 'revise'));
alter table quote_feedbacks add constraint quote_feedbacks_resulted_kind_check check (resulted_quote_id is null or kind = 'revise');
