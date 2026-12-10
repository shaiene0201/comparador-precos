-- Fase 3: listas partilhadas, convites e favoritos.
-- Correr uma vez no Supabase: SQL Editor -> New query -> colar tudo -> Run.

-- ---------------------------------------------------------------- tabelas

create table if not exists public.perfis (
  id uuid primary key references auth.users on delete cascade,
  nome text,
  email text,
  foto text
);

create table if not exists public.listas (
  id uuid primary key default gen_random_uuid(),
  nome text not null check (length(trim(nome)) > 0),
  dono uuid not null default auth.uid() references auth.users on delete cascade,
  criada_em timestamptz not null default now()
);

create table if not exists public.membros_lista (
  lista_id uuid not null references public.listas on delete cascade,
  user_id uuid not null references auth.users on delete cascade,
  entrou_em timestamptz not null default now(),
  primary key (lista_id, user_id)
);

create table if not exists public.convites (
  id uuid primary key default gen_random_uuid(),
  lista_id uuid not null references public.listas on delete cascade,
  email text not null check (position('@' in email) > 1),
  criado_por uuid default auth.uid() references auth.users on delete set null,
  criado_em timestamptz not null default now(),
  unique (lista_id, email)
);

create table if not exists public.itens_lista (
  id uuid primary key default gen_random_uuid(),
  lista_id uuid not null references public.listas on delete cascade,
  nome text not null check (length(trim(nome)) > 0),
  quantidade int not null default 1 check (quantidade between 1 and 99),
  comprado boolean not null default false,
  -- preenchido quando o item e de um mercado especifico (ex.: marca propria)
  mercado text check (mercado in ('continente', 'pingodoce', 'auchan', 'mercadona', 'lidl')),
  criado_por uuid default auth.uid() references auth.users on delete set null,
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);
create index if not exists itens_lista_lista_idx on public.itens_lista (lista_id);

create table if not exists public.favoritos (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  nome text not null check (length(trim(nome)) > 0),
  mercado text check (mercado in ('continente', 'pingodoce', 'auchan', 'mercadona', 'lidl')),
  criado_em timestamptz not null default now(),
  unique nulls not distinct (user_id, nome, mercado)
);

-- ---------------------------------------------------------------- funcoes e gatilhos

-- perfil criado automaticamente no primeiro login (nome e foto da conta Google)
create or replace function public.criar_perfil() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.perfis (id, nome, email, foto)
  values (new.id,
          coalesce(new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'name', split_part(new.email, '@', 1)),
          lower(new.email),
          new.raw_user_meta_data->>'avatar_url')
  on conflict (id) do update set nome = excluded.nome, email = excluded.email, foto = excluded.foto;
  return new;
end $$;

drop trigger if exists ao_criar_utilizador on auth.users;
create trigger ao_criar_utilizador after insert on auth.users
  for each row execute function public.criar_perfil();

-- quem cria a lista passa a ser membro dela
create or replace function public.dono_entra_na_lista() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.membros_lista (lista_id, user_id) values (new.id, new.dono)
  on conflict do nothing;
  return new;
end $$;

drop trigger if exists ao_criar_lista on public.listas;
create trigger ao_criar_lista after insert on public.listas
  for each row execute function public.dono_entra_na_lista();

create or replace function public.tocar_atualizado_em() returns trigger
language plpgsql as $$
begin
  new.atualizado_em = now();
  return new;
end $$;

drop trigger if exists itens_atualizado_em on public.itens_lista;
create trigger itens_atualizado_em before update on public.itens_lista
  for each row execute function public.tocar_atualizado_em();

-- "security definer" evita que as regras de acesso se chamem a si proprias em ciclo
create or replace function public.e_membro(lista uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.membros_lista where lista_id = lista and user_id = auth.uid());
$$;

-- converte os convites enviados para o email de quem fez login em acesso as listas
create or replace function public.aceitar_convites() returns int
language plpgsql security definer set search_path = public as $$
declare
  meu_email text := lower(auth.jwt()->>'email');
  n int;
begin
  if auth.uid() is null or meu_email is null then
    return 0;
  end if;
  insert into public.membros_lista (lista_id, user_id)
    select lista_id, auth.uid() from public.convites where lower(email) = meu_email
  on conflict do nothing;
  get diagnostics n = row_count;
  delete from public.convites where lower(email) = meu_email;
  return n;
end $$;

-- ---------------------------------------------------------------- regras de acesso (RLS)

alter table public.perfis enable row level security;
alter table public.listas enable row level security;
alter table public.membros_lista enable row level security;
alter table public.convites enable row level security;
alter table public.itens_lista enable row level security;
alter table public.favoritos enable row level security;

-- perfis: vejo o meu e os de quem partilha alguma lista comigo
drop policy if exists perfis_ver on public.perfis;
create policy perfis_ver on public.perfis for select to authenticated using (
  id = auth.uid() or exists (
    select 1 from public.membros_lista a join public.membros_lista b on a.lista_id = b.lista_id
    where a.user_id = auth.uid() and b.user_id = perfis.id)
);

drop policy if exists listas_ver on public.listas;
create policy listas_ver on public.listas for select to authenticated using (dono = auth.uid() or public.e_membro(id));
drop policy if exists listas_criar on public.listas;
create policy listas_criar on public.listas for insert to authenticated with check (dono = auth.uid());
drop policy if exists listas_editar on public.listas;
create policy listas_editar on public.listas for update to authenticated using (public.e_membro(id)) with check (public.e_membro(id));
drop policy if exists listas_apagar on public.listas;
create policy listas_apagar on public.listas for delete to authenticated using (dono = auth.uid());

drop policy if exists membros_ver on public.membros_lista;
create policy membros_ver on public.membros_lista for select to authenticated using (public.e_membro(lista_id));
-- sair de uma lista, ou o dono remover alguem
drop policy if exists membros_sair on public.membros_lista;
create policy membros_sair on public.membros_lista for delete to authenticated using (
  user_id = auth.uid() or exists (select 1 from public.listas l where l.id = lista_id and l.dono = auth.uid())
);

drop policy if exists convites_ver on public.convites;
create policy convites_ver on public.convites for select to authenticated using (public.e_membro(lista_id));
drop policy if exists convites_criar on public.convites;
create policy convites_criar on public.convites for insert to authenticated with check (public.e_membro(lista_id));
drop policy if exists convites_apagar on public.convites;
create policy convites_apagar on public.convites for delete to authenticated using (public.e_membro(lista_id));

drop policy if exists itens_tudo on public.itens_lista;
create policy itens_tudo on public.itens_lista for all to authenticated
  using (public.e_membro(lista_id)) with check (public.e_membro(lista_id));

drop policy if exists favoritos_meus on public.favoritos;
create policy favoritos_meus on public.favoritos for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

-- ---------------------------------------------------------------- tempo real

alter table public.itens_lista replica identity full;
do $$
begin
  begin
    alter publication supabase_realtime add table public.itens_lista;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.membros_lista;
  exception when duplicate_object then null;
  end;
end $$;
