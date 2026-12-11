-- Run only after supabase_schema.sql. Identical to the authenticated Data API role.
-- Temporary identities and rows are rolled back at the end. No email is sent.
begin;
insert into auth.users (id, email) values
  ('42424242-0000-4000-8000-000000000001', 'wp-rls-a@example.invalid'),
  ('42424242-0000-4000-8000-000000000002', 'wp-rls-b@example.invalid');
set local role authenticated;
select set_config('request.jwt.claim.sub','42424242-0000-4000-8000-000000000001',true);
insert into public.profiles (name) values ('RLS user A');
insert into public.finance_records (kind, category, amount) values ('income','RLS user A',110);
insert into public.plans (title, category, report) values ('RLS user A','Comparison','{}');
insert into public.finance_schedule (id, label, category, amount, due_date, anchor_day, kind, cadence)
values ('42424242-0000-4000-8000-000000000010','RLS rent','Rent',15,'2025-01-31',31,'expense','monthly');

select set_config('request.jwt.claim.sub','42424242-0000-4000-8000-000000000002',true);
insert into public.profiles (name) values ('RLS user B');
insert into public.finance_records (kind, category, amount) values ('income','RLS user B',220);
insert into public.plans (title, category, report) values ('RLS user B','Comparison','{}');
insert into public.finance_schedule (label, category, amount, due_date, anchor_day, kind)
values ('RLS tuition','Education',20,'2025-01-15',15,'expense');

do $$
declare table_name text; seen bigint; changed bigint;
begin
  foreach table_name in array array['profiles','finance_records','plans','finance_schedule'] loop
    execute format('select count(*) from public.%I', table_name) into seen;
    if seen <> 1 then raise exception 'User B does not see exactly one row in %', table_name; end if;
    execute format('update public.%I set user_id = user_id where user_id = %L', table_name,
                   '42424242-0000-4000-8000-000000000001');
    get diagnostics changed = row_count;
    if changed <> 0 then raise exception 'User B updated user A row in %', table_name; end if;
    execute format('delete from public.%I where user_id = %L', table_name,
                   '42424242-0000-4000-8000-000000000001');
    get diagnostics changed = row_count;
    if changed <> 0 then raise exception 'User B deleted user A row in %', table_name; end if;
  end loop;

  begin
    insert into public.finance_records (user_id, kind, category, amount)
    values ('42424242-0000-4000-8000-000000000001','expense','Forged owner',10);
    raise exception 'User B inserted a row owned by user A';
  exception when insufficient_privilege then null;
  end;
  begin
    perform public.record_scheduled_flow('42424242-0000-4000-8000-000000000010','2025-01-31',current_date);
    raise check_violation using message = 'User B posted a scheduled payment for user A';
  exception when raise_exception then null;
  end;
end $$;

select set_config('request.jwt.claim.sub','42424242-0000-4000-8000-000000000001',true);
do $$
begin
  if (select sum(amount) from public.finance_records) is distinct from 110::numeric
     or (select name from public.profiles) is distinct from 'RLS user A'
     or (select title from public.plans) is distinct from 'RLS user A' then
    raise exception 'User A did not see only its own records';
  end if;
end $$;
insert into public.finance_records (id, kind, category, amount)
values ('42424242-0000-4000-8000-000000000011','debt','Test obligation',25);
update public.finance_schedule set debt_id = '42424242-0000-4000-8000-000000000011'
where id = '42424242-0000-4000-8000-000000000010';
select public.record_scheduled_flow('42424242-0000-4000-8000-000000000010','2025-01-31',current_date);
do $$
begin
  if (select due_date from public.finance_schedule where label = 'RLS rent') <> date '2025-02-28'
     or (select amount from public.finance_records where category = 'Test obligation') <> 10
     or (select count(*) from public.finance_records where kind = 'expense' and category = 'Rent') <> 1 then
    raise exception 'Posting did not update the ledger, debt and schedule together';
  end if;
  begin
    perform public.record_scheduled_flow('42424242-0000-4000-8000-000000000010','2025-01-31',current_date);
    raise check_violation using message = 'The same scheduled payment was posted twice';
  exception when raise_exception then null;
  end;
end $$;
select 'PASS: schedules isolated, payment posted once, debt reduced and recurring date advanced' as isolation_result;
rollback;

