alter table messages drop constraint messages_language_ai_only;
alter table messages drop constraint messages_language_code;
alter table messages drop column language;

drop table translations;
