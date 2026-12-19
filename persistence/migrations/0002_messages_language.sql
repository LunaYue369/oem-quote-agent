alter table messages add column language text;

alter table messages add constraint messages_language_ai_only check (speaker = 'ai' or language is null);
alter table messages add constraint messages_language_code check (language ~ '^[a-z]{2,3}(-[A-Z][a-z]{3})?$');
