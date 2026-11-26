-- First-party product orgs. Teams sign up on their own, so one company can have several orgs, and some sign up
-- with personal email (domain is then unusable for matching).
with src as (
  select * from read_csv('{{ var("raw_dir") }}/product_orgs.csv', header = true, all_varchar = true)
)
select
  'product:' || org_id                                       as record_id,
  'product'                                                  as source,
  org_id                                                     as source_id,
  org_name                                                   as name_raw,
  case when regexp_matches(lower(org_name), '''s org$') then null else {{ norm_name('org_name') }} end as name_norm,
  case when {{ free_mail('lower(email_domain)') }} then null else lower(email_domain) end as domain,
  lower(email_domain)                                        as email_domain,
  cast(null as varchar)                                      as country_iso,
  cast(created_at as date)                                   as created_at,
  cast(seats as integer)                                     as seats,
  cast(spend_30d_usd as double)                              as spend_30d_usd,
  cast(created_at as date)                                   as as_of
from src
