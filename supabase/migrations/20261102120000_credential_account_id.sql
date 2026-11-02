-- A key submission can now carry the MetaApi account id it is for.
--
-- The 2026-11-02 incident: the bot's MetaApi account was deleted and re-added
-- under a new id, and the id lives in the bot's settings file (SSM), not on
-- the Settings page - so pasting a fresh key alone could not fix it. A
-- submission is now a pair: the key and, optionally, the account it should
-- trade on. The bot applies both together.
--
-- Additive only: one nullable column, no existing row changes. The account id
-- is not a secret (the portal already shows it), so unlike the token it is
-- readable. The CHECK is the same allowlist the portal and the bot use before
-- an id is put into a MetaApi URL.

alter table public.credential_submissions
    add column account_id text
        check (account_id is null or account_id ~ '^[A-Za-z0-9-]{8,64}$');

grant insert (account_id) on public.credential_submissions to authenticated;
grant select (account_id) on public.credential_submissions to authenticated;
