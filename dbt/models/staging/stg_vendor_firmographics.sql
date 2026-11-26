-- Third-party firmographics. Clean names and taxonomy, but domains can lag a rebrand and records can repeat.
with src as (
  select * from read_csv('{{ var("raw_dir") }}/vendor_firmographics.csv', header = true, all_varchar = true)
)
select
  'vendor:' || vendor_id                       as record_id,
  'vendor'                                     as source,
  vendor_id                                    as source_id,
  legal_name                                   as name_raw,
  {{ norm_name('legal_name') }}                as name_norm,
  {{ norm_domain('domain') }}                  as domain,
  hq_country                                   as country_iso,
  i.canonical                                  as industry,
  cast(employees as integer)                   as employees,
  cast(revenue_usd as bigint)                  as annual_revenue_usd,
  {{ norm_domain('parent_domain') }}           as parent_domain,
  description,
  cast(updated_at as date)                     as as_of
from src
left join {{ ref('industry_map') }} i on i.raw = src.industry
