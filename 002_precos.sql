-- Fase 4: produtos, precos, equivalencias, escolhas, correcoes de loja e pedidos de atualizacao.
-- Correr uma vez no Supabase: SQL Editor -> New query -> colar tudo -> Run.
-- Pressupoe que o 001_listas.sql ja foi corrido.

-- chave de comparacao de um nome: minusculas, sem acentos, espacos normalizados
create or replace function public.chave_termo(nome text) returns text
language sql immutable as $$
  select regexp_replace(
           translate(lower(trim(nome)),
             'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn'),
           '\s+', ' ', 'g');
$$;

-- ---------------------------------------------------------------- tabelas

create table if not exists public.produtos (
  id bigint generated always as identity primary key,
  mercado text not null,
  url text not null unique,
  nome text not null default '',
  marca text not null default '',
  categoria text not null default '',
  embalagem text not null default '',      -- como o site escreve ("emb. 6 x 1 lt")
  unidades int,                             -- 1 = individual, >1 = pack
  qtd_unidade numeric,                      -- L, kg ou 1 (unidades)
  medida text,                              -- 'L' | 'kg' | 'un'
  preco numeric,                            -- com cartao de fidelizacao quando o site mostra
  preco_antes numeric,
  promocao boolean not null default false,
  promo_texto text not null default '',
  disponivel boolean not null default true,
  preco_em timestamptz,                     -- quando o preco foi lido pela ultima vez
  visto_em timestamptz not null default now()
);
create index if not exists produtos_mercado_idx on public.produtos (mercado);

-- cada item generico que alguem escreveu numa lista ("leite meio-gordo")
create table if not exists public.termos (
  id bigint generated always as identity primary key,
  nome text not null,
  chave text not null unique,
  estado text not null default 'pendente' check (estado in ('pendente', 'pronto', 'sem_resultados', 'erro')),
  pedido_em timestamptz not null default now(),
  descoberto_em timestamptz,               -- ultima procura de produtos nos sitemaps
  nota text not null default ''
);

-- resultado da equivalencia: que produtos servem para cada termo
create table if not exists public.termo_produto (
  termo_id bigint not null references public.termos on delete cascade,
  produto_id bigint not null references public.produtos on delete cascade,
  entra boolean not null,
  certeza text not null default 'alta' check (certeza in ('alta', 'baixa')),
  motivo text not null default '',
  seccao text not null default 'individual', -- 'individual' | 'pack' | tamanho do ovo (XL, L, M/L...)
  primary key (termo_id, produto_id)
);
create index if not exists termo_produto_termo_idx on public.termo_produto (termo_id);

-- escolhas guardadas por lista: excluir uma opcao ou fixar um produto
create table if not exists public.escolhas (
  lista_id uuid not null references public.listas on delete cascade,
  termo_id bigint not null references public.termos on delete cascade,
  produto_id bigint not null references public.produtos on delete cascade,
  tipo text not null check (tipo in ('excluir', 'fixar')),
  user_id uuid default auth.uid() references auth.users on delete set null,
  criado_em timestamptz not null default now(),
  primary key (lista_id, termo_id, produto_id)
);

-- preco visto na loja por um utilizador; vale ate o site mudar o preco
create table if not exists public.correcoes_loja (
  id bigint generated always as identity primary key,
  produto_id bigint not null references public.produtos on delete cascade,
  preco numeric not null check (preco > 0),
  preco_site numeric,                       -- preco do site no momento da correcao
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  criado_em timestamptz not null default now()
);
create index if not exists correcoes_produto_idx on public.correcoes_loja (produto_id, criado_em desc);

create table if not exists public.pedidos_atualizacao (
  id bigint generated always as identity primary key,
  lista_id uuid not null references public.listas on delete cascade,
  pedido_por uuid default auth.uid() references auth.users on delete set null,
  estado text not null default 'pendente' check (estado in ('pendente', 'a_correr', 'feito', 'erro')),
  total int not null default 0,
  feitos int not null default 0,
  nota text not null default '',
  criado_em timestamptz not null default now(),
  terminado_em timestamptz
);

alter table public.itens_lista add column if not exists termo_id bigint references public.termos on delete set null;

-- ---------------------------------------------------------------- ligacao automatica item -> termo

create or replace function public.garantir_termo(p_nome text) returns bigint
language plpgsql security definer set search_path = public as $$
declare
  k text := public.chave_termo(p_nome);
  tid bigint;
begin
  if k is null or k = '' then return null; end if;
  insert into public.termos (nome, chave) values (trim(p_nome), k)
    on conflict (chave) do nothing;
  select id into tid from public.termos where chave = k;
  return tid;
end $$;

create or replace function public.ligar_item_termo() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if tg_op = 'INSERT' or new.nome is distinct from old.nome then
    new.termo_id := public.garantir_termo(new.nome);
  end if;
  return new;
end $$;

drop trigger if exists itens_ligar_termo on public.itens_lista;
create trigger itens_ligar_termo before insert or update of nome on public.itens_lista
  for each row execute function public.ligar_item_termo();

-- itens que ja existiam antes desta fase
update public.itens_lista set termo_id = public.garantir_termo(nome) where termo_id is null;

-- ---------------------------------------------------------------- regras de acesso (RLS)

alter table public.produtos enable row level security;
alter table public.termos enable row level security;
alter table public.termo_produto enable row level security;
alter table public.escolhas enable row level security;
alter table public.correcoes_loja enable row level security;
alter table public.pedidos_atualizacao enable row level security;

-- precos e equivalencias sao de todos (so a recolha, com a chave secreta, escreve)
drop policy if exists produtos_ver on public.produtos;
create policy produtos_ver on public.produtos for select to authenticated using (true);
drop policy if exists termos_ver on public.termos;
create policy termos_ver on public.termos for select to authenticated using (true);
drop policy if exists termo_produto_ver on public.termo_produto;
create policy termo_produto_ver on public.termo_produto for select to authenticated using (true);

drop policy if exists escolhas_tudo on public.escolhas;
create policy escolhas_tudo on public.escolhas for all to authenticated
  using (public.e_membro(lista_id)) with check (public.e_membro(lista_id));

-- correcoes: todos veem, cada um grava em seu nome, qualquer um pode desfazer
drop policy if exists correcoes_ver on public.correcoes_loja;
create policy correcoes_ver on public.correcoes_loja for select to authenticated using (true);
drop policy if exists correcoes_criar on public.correcoes_loja;
create policy correcoes_criar on public.correcoes_loja for insert to authenticated with check (user_id = auth.uid());
drop policy if exists correcoes_apagar on public.correcoes_loja;
create policy correcoes_apagar on public.correcoes_loja for delete to authenticated using (true);

drop policy if exists pedidos_ver on public.pedidos_atualizacao;
create policy pedidos_ver on public.pedidos_atualizacao for select to authenticated using (public.e_membro(lista_id));
drop policy if exists pedidos_criar on public.pedidos_atualizacao;
create policy pedidos_criar on public.pedidos_atualizacao for insert to authenticated
  with check (public.e_membro(lista_id) and pedido_por = auth.uid());

-- o perfil de quem corrigiu um preco aparece na etiqueta "visto na loja por ..."
drop policy if exists perfis_ver on public.perfis;
create policy perfis_ver on public.perfis for select to authenticated using (
  id = auth.uid()
  or exists (select 1 from public.membros_lista a join public.membros_lista b on a.lista_id = b.lista_id
             where a.user_id = auth.uid() and b.user_id = perfis.id)
  or exists (select 1 from public.correcoes_loja c where c.user_id = perfis.id)
);

-- ---------------------------------------------------------------- tempo real

do $$
begin
  begin alter publication supabase_realtime add table public.pedidos_atualizacao; exception when duplicate_object then null; end;
  begin alter publication supabase_realtime add table public.correcoes_loja; exception when duplicate_object then null; end;
  begin alter publication supabase_realtime add table public.escolhas; exception when duplicate_object then null; end;
end $$;
alter table public.correcoes_loja replica identity full;
alter table public.escolhas replica identity full;
