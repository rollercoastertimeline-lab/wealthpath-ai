begin;

create table if not exists public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade default auth.uid(),
  name text not null default '' check (char_length(name) <= 100),
  country text not null default 'Pakistan' check (char_length(country) <= 100),
  city text not null default '' check (char_length(city) <= 100),
  currency text not null default 'PKR' check (currency in ('PKR','USD','EUR','GBP','AED')),
  goal text not null default '' check (char_length(goal) <= 300),
  risk text not null default 'Moderate' check (risk in ('Low','Moderate','High'))
);

create table if not exists public.finance_records (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
  kind text not null check (kind in ('income','expense','opening','reserve','debt','goal','capital')),
  category text not null check (char_length(category) between 1 and 100),
  amount numeric(16,2) not null check (amount >= 0),
  check (kind not in ('income','expense') or amount > 0),
  entry_date date not null default current_date
);
-- Snapshots and caps are singular. Debt and goal records can be itemized.
drop index if exists public.finance_settings_unique;
create unique index if not exists finance_settings_unique
  on public.finance_records (user_id, kind) where kind in ('opening','reserve','capital');
create index if not exists finance_user_date on public.finance_records (user_id, entry_date desc);

alter table public.profiles add column if not exists investment_months integer
  check (investment_months between 1 and 120);
alter table public.profiles add column if not exists liquidity_buffer numeric(16,2)
  not null default 0 check (liquidity_buffer >= 0);
alter table public.profiles add column if not exists planning_reviewed boolean not null default false;
alter table public.profiles add column if not exists protect_goal boolean not null default false;
alter table public.profiles add column if not exists stress_expense numeric(16,2) check (stress_expense >= 0);
create unique index if not exists finance_owner_record on public.finance_records (user_id, id);

create table if not exists public.finance_schedule (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  label text not null check (char_length(trim(label)) between 1 and 100),
  category text not null check (char_length(trim(category)) between 1 and 100),
  amount numeric(16,2) not null check (amount > 0 and amount <= 1000000000000),
  due_date date not null check (due_date between '2000-01-01' and '2200-12-31'),
  anchor_day integer not null check (anchor_day between 1 and 31),
  kind text not null check (kind in ('income','expense')),
  priority text not null default 'Essential' check (priority in ('Essential','Important','Optional')),
  confirmed boolean not null default false,
  cadence text not null default 'once' check (cadence in ('once','monthly')),
  active boolean not null default true,
  debt_id uuid,
  check (debt_id is null or kind = 'expense'),
  check (kind = 'income' or not confirmed),
  foreign key (user_id, debt_id) references public.finance_records (user_id, id) on delete set null (debt_id)
);
create index if not exists finance_schedule_user_date on public.finance_schedule (user_id, due_date, id);

create table if not exists public.plans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
  title text not null check (char_length(title) between 1 and 160),
  category text not null check (category in ('Investment','Business','Comparison','Personal finance')),
  created_at timestamptz not null default now(),
  report jsonb not null check (jsonb_typeof(report) = 'object')
);
create index if not exists plans_user_date on public.plans (user_id, created_at desc);

do $$
declare table_name text;
begin
  foreach table_name in array array['profiles','finance_records','plans','finance_schedule'] loop
    execute format('alter table public.%I enable row level security', table_name);
    execute format('revoke all on public.%I from anon, authenticated', table_name);
    execute format('grant select, insert, update, delete on public.%I to authenticated', table_name);
    execute format('drop policy if exists own_rows on public.%I', table_name);
    execute format('create policy own_rows on public.%I for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id)', table_name);
  end loop;
end $$;

-- Post and roll forward atomically. The expected date rejects a stale or retried submission.
create or replace function public.record_scheduled_flow(
  schedule_id uuid, expected_due date, actual_date date
) returns uuid language plpgsql security invoker set search_path = '' as $$
declare
  item public.finance_schedule%rowtype;
  recorded_id uuid;
  next_month date;
  next_due date;
begin
  if actual_date is null or actual_date > current_date or actual_date < date '2000-01-01' then
    raise exception 'Choose the actual transaction date.';
  end if;
  select * into item from public.finance_schedule where id = schedule_id and user_id = auth.uid() for update;
  if not found or not item.active or item.due_date is distinct from expected_due then
    raise exception 'This payment was already recorded or the schedule changed. Reload and try again.';
  end if;
  if item.cadence = 'monthly' then
    next_month := (date_trunc('month', item.due_date::timestamp) + interval '1 month')::date;
    next_due := least(next_month + (item.anchor_day - 1),
                      (next_month + interval '1 month - 1 day')::date);
  end if;
  insert into public.finance_records (kind, category, amount, entry_date)
  values (item.kind, item.category, item.amount, actual_date) returning id into recorded_id;
  if item.debt_id is not null then
    if exists (select 1 from public.finance_records where id = item.debt_id and kind = 'debt'
               and entry_date > actual_date) then
      raise exception 'The payment predates the obligation balance. Confirm the current balance first.';
    end if;
    update public.finance_records set amount = greatest(0, amount - item.amount)
    where id = item.debt_id and user_id = auth.uid() and kind = 'debt';
    if not found then raise exception 'The linked obligation is no longer available.'; end if;
  end if;
  update public.finance_schedule set due_date = coalesce(next_due, item.due_date),
    active = next_due is not null,
    confirmed = false
  where id = item.id;
  return recorded_id;
end;
$$;
revoke all on function public.record_scheduled_flow(uuid, date, date) from public, anon;
grant execute on function public.record_scheduled_flow(uuid, date, date) to authenticated;
commit;
