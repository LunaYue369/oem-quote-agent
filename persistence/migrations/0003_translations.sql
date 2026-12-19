create table translations (
    language text primary key,
    source_hash text not null,
    texts jsonb not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),

    constraint translations_language_code check (language ~ '^[a-z]{2,3}(-[A-Z][a-z]{3})?$'),
    constraint translations_language_not_zh_en check (language !~ '^(zh|en)(-|$)'),
    constraint translations_source_hash_sha256 check (source_hash ~ '^[0-9a-f]{64}$'),
    constraint translations_texts_object check (jsonb_typeof(texts) = 'object')
);
