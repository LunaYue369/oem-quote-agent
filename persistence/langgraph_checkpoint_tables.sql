create table if not exists checkpoint_migrations (
    v  integer primary key
);

create table if not exists checkpoints (
    thread_id             text not null,
    checkpoint_ns         text not null default '',
    checkpoint_id         text not null,
    parent_checkpoint_id  text,
    type                  text,
    checkpoint            jsonb not null,
    metadata              jsonb not null default '{}',
    primary key (thread_id, checkpoint_ns, checkpoint_id)
);

create index concurrently if not exists checkpoints_thread_id_idx on checkpoints (thread_id);

create table if not exists checkpoint_blobs (
    thread_id      text not null,
    checkpoint_ns  text not null default '',
    channel        text not null,
    version        text not null,
    type           text not null,
    blob           bytea,
    primary key (thread_id, checkpoint_ns, channel, version)
);

create index concurrently if not exists checkpoint_blobs_thread_id_idx on checkpoint_blobs (thread_id);

create table if not exists checkpoint_writes (
    thread_id      text not null,
    checkpoint_ns  text not null default '',
    checkpoint_id  text not null,
    task_id        text not null,
    idx            integer not null,
    channel        text not null,
    type           text,
    blob           bytea not null,
    task_path      text not null default '',
    primary key (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);

create index concurrently if not exists checkpoint_writes_thread_id_idx on checkpoint_writes (thread_id);
