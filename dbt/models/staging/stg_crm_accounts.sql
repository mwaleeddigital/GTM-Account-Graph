-- Salesforce Account export. Reps type these by hand: casing, legal suffixes, URLs with paths, country spellings.
with src as (
  select * from read_csv('{{ var("raw_dir") }}/crm_accounts.csv', header = true, all_varchar = true)
)
select
  'crm:' || "Id"                                        as record_id,
  'crm'                                                 as source,
  "Id"                                                  as source_id,
  "Name"                                                as name_raw,
  {{ norm_name('"Name"') }}                             as name_norm,
  {{ norm_domain('"Website"') }}                        as domain,
  c.iso                                                 as country_iso,
  i.canonical                                           as industry,
  try_cast(nullif("NumberOfEmployees", '') as integer)  as employees,
  "OwnerId"                                             as owner_id,
  nullif("ParentId", '')                                as parent_source_id,
  cast("LastModifiedDate" as date)                      as as_of
from src
left join {{ ref('country_map') }} c on c.raw = src."BillingCountry"
left join {{ ref('industry_map') }} i on i.raw = src."Industry"
