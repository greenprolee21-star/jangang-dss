-- 장항 재자연화 DSS 초기 스키마
-- 출처·수치·검증을 한 데이터베이스에서 관리한다. 검증 판정은 추가만 가능(수정·삭제 불가)하다.

create extension if not exists postgis with schema extensions;
create extension if not exists pg_trgm with schema extensions;
create extension if not exists vector with schema extensions;

-- ---------- 출처와 RAG 증거 ----------
create table public.sources (
  source_id    text primary key,
  title        text not null,
  kind         text not null check (kind in ('law', 'report', 'paper', 'dataset', 'slide')),
  publisher    text,
  published_on date,
  is_primary   boolean not null default false,
  url          text,
  storage_path text,              -- Supabase Storage의 원문 위치 (공개 버킷 금지)
  added_by     uuid default auth.uid(),
  created_at   timestamptz not null default now()
);

create table public.source_chunks (
  id          bigint generated always as identity primary key,
  source_id   text not null references public.sources on delete cascade,
  page        int,
  chunk_index int not null,
  content     text not null,
  fts         tsvector generated always as (to_tsvector('simple', content)) stored,
  embedding   extensions.vector(384),   -- 선택: 의미 검색을 붙일 때 사용
  unique (source_id, chunk_index)
);
create index source_chunks_fts_idx on public.source_chunks using gin (fts);
create index source_chunks_trgm_idx on public.source_chunks using gin (content extensions.gin_trgm_ops);

-- 핵심어로 증거 조각을 찾는다. src를 주면 그 출처 안에서만 찾는다.
create or replace function public.search_evidence(q text, src text default null, k int default 8)
returns table (chunk_id bigint, source_id text, page int, content text, score real)
language sql stable
set search_path = public, extensions
as $$
  select c.id, c.source_id, c.page, c.content,
         (word_similarity(q, c.content) + ts_rank(c.fts, websearch_to_tsquery('simple', q)))::real as score
  from public.source_chunks c
  where (src is null or c.source_id = src)
    and (q <% c.content or c.fts @@ websearch_to_tsquery('simple', q))
  order by score desc
  limit k;
$$;

-- ---------- 대상지 데이터 ----------
create table public.zones (
  zone_id       text primary key,
  name          text not null,
  lat           double precision not null,
  lon           double precision not null,
  half_m        double precision not null,
  land_cover    text not null,
  current_mgmt  text,
  residual_risk double precision check (residual_risk between 0 and 1),
  uncertainty   double precision check (uncertainty between 0 and 1),
  n_samples     int,
  area_ha       double precision,
  geom          extensions.geometry(Polygon, 4326),  -- 표시용. 분석은 zones_5186 사용
  is_mock       boolean not null default true
);

-- lat/lon/half_m에서 사각형 경계를 만든다 (EPSG:5186에서 미터 단위로 확장 후 되돌림)
create or replace function public.zones_fill_geom() returns trigger
language plpgsql
set search_path = public, extensions
as $$
begin
  if new.geom is null then
    new.geom := st_transform(
      st_expand(st_transform(st_setsrid(st_makepoint(new.lon, new.lat), 4326), 5186), new.half_m),
      4326);
  end if;
  return new;
end;
$$;
create trigger zones_fill_geom before insert or update on public.zones
  for each row execute function public.zones_fill_geom();

create view public.zones_5186 with (security_invoker = true) as
  select zone_id, name, extensions.st_transform(geom, 5186) as geom from public.zones;

create table public.samples (
  id          bigint generated always as identity primary key,
  zone_id     text references public.zones,
  point_id    text,
  geom        extensions.geometry(Point, 5186),
  depth_m     double precision,
  substance   text not null,
  value_mgkg  double precision,
  sampled_on  date,
  source_id   text references public.sources,
  page        int,
  coord_source text check (coord_source in ('table', 'drawing', 'mock')),
  is_mock     boolean not null default true
);

create table public.standards (
  substance   text not null,
  region      text not null default '1지역',
  value_mgkg  double precision not null,
  source_id   text references public.sources,
  page        int,
  primary key (substance, region)
);

create table public.alternatives (
  alt_id             text primary key,
  name               text not null,
  owner              text,
  risk_reduction     double precision check (risk_reduction between 0 and 1),
  allowed_land_cover text not null default 'all'
);

create table public.alternative_scores (
  alt_id    text references public.alternatives on delete cascade,
  criterion text not null,
  value     double precision not null,
  unit      text,
  source_id text references public.sources,
  page      int,
  is_mock   boolean not null default true,
  primary key (alt_id, criterion)
);

-- ---------- 수치 레지스트리와 검증 ----------
create table public.claims (
  claim_id  text primary key,
  subject   text not null,
  value     double precision,
  unit      text,
  source_id text references public.sources,
  page      int,
  used_in   text not null,
  is_mock   boolean not null default false
);

create type public.verdict as enum
  ('SUPPORTED', 'NOT_FOUND', 'CONTESTED', 'CONFIRMED', 'NEEDS_PRIMARY', 'REFUTED', 'UNVERIFIABLE');

create table public.verifications (
  id         bigint generated always as identity primary key,
  claim_id   text not null references public.claims,
  stage      text not null check (stage in ('deterministic', 'adversarial')),
  verdict    public.verdict not null,
  chunk_id   bigint references public.source_chunks,
  quote      text,
  reason     text,
  verifier   text not null,
  created_at timestamptz not null default now()
);

-- 인용문은 증거 조각 원문에 글자 그대로 있어야 한다 (환각 인용 차단)
create or replace function public.verifications_check_quote() returns trigger
language plpgsql as $$
declare body text;
begin
  if new.stage = 'adversarial' and new.verdict in ('CONFIRMED', 'NEEDS_PRIMARY', 'REFUTED') then
    if new.chunk_id is null or new.quote is null then
      raise exception '판정 %에는 chunk_id와 quote가 필요하다', new.verdict;
    end if;
    select content into body from public.source_chunks where id = new.chunk_id;
    if body is null or position(new.quote in body) = 0 then
      raise exception 'quote가 chunk % 원문에 없다', new.chunk_id;
    end if;
  end if;
  return new;
end;
$$;
create trigger verifications_check_quote before insert on public.verifications
  for each row execute function public.verifications_check_quote();

create view public.claim_status with (security_invoker = true) as
  select distinct on (c.claim_id)
         c.claim_id, c.subject, c.value, c.unit, c.used_in, c.is_mock,
         v.stage, v.verdict, v.reason, v.created_at
  from public.claims c
  left join public.verifications v on v.claim_id = c.claim_id
  order by c.claim_id, (v.stage = 'adversarial') desc nulls last, v.created_at desc nulls last;

-- ---------- 접근 권한 (RLS) ----------
alter table public.sources            enable row level security;
alter table public.source_chunks      enable row level security;
alter table public.zones              enable row level security;
alter table public.samples            enable row level security;
alter table public.standards          enable row level security;
alter table public.alternatives       enable row level security;
alter table public.alternative_scores enable row level security;
alter table public.claims             enable row level security;
alter table public.verifications      enable row level security;

-- 대시보드(anon 키)는 화면에 필요한 표만 읽는다
create policy "public read" on public.zones              for select to anon, authenticated using (true);
create policy "public read" on public.standards          for select to anon, authenticated using (true);
create policy "public read" on public.alternatives       for select to anon, authenticated using (true);
create policy "public read" on public.alternative_scores for select to anon, authenticated using (true);
create policy "public read" on public.claims             for select to anon, authenticated using (true);
create policy "public read" on public.verifications      for select to anon, authenticated using (true);

-- 원자료·원문 조각은 로그인한 팀원만 읽는다
create policy "team read" on public.sources       for select to authenticated using (true);
create policy "team read" on public.source_chunks for select to authenticated using (true);
create policy "team read" on public.samples       for select to authenticated using (true);

-- 팀원은 데이터를 쓰고 고칠 수 있다
create policy "team write" on public.sources            for all to authenticated using (true) with check (true);
create policy "team write" on public.source_chunks      for all to authenticated using (true) with check (true);
create policy "team write" on public.zones              for all to authenticated using (true) with check (true);
create policy "team write" on public.samples            for all to authenticated using (true) with check (true);
create policy "team write" on public.standards          for all to authenticated using (true) with check (true);
create policy "team write" on public.alternatives       for all to authenticated using (true) with check (true);
create policy "team write" on public.alternative_scores for all to authenticated using (true) with check (true);
create policy "team write" on public.claims             for all to authenticated using (true) with check (true);

-- 검증 판정은 추가만 가능하다 (수정·삭제 정책 없음)
create policy "team append" on public.verifications for insert to authenticated with check (true);
