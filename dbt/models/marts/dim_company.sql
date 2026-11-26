-- The canonical company: one row per real-world company, every attribute with its source and age.
with p as (select * from {{ ref('company_attribute_provenance') }}),
w as (
  select company_key,
    max(value) filter (where attribute = 'legal_name')                          as legal_name,
    max(value) filter (where attribute = 'domain')                              as domain,
    max(try_cast(value as integer)) filter (where attribute = 'employees')      as employees,
    max(value) filter (where attribute = 'industry')                            as industry,
    max(value) filter (where attribute = 'hq_country')                          as hq_country,
    max(try_cast(value as bigint)) filter (where attribute = 'annual_revenue_usd') as annual_revenue_usd,
    max(source) filter (where attribute = 'employees')                          as employees_source,
    max(as_of) filter (where attribute = 'employees')                           as employees_as_of,
    bool_or(conflict)                                                           as has_conflict,
    bool_or(not fresh)                                                          as has_stale_attribute
  from p group by 1
),
src as (
  select company_key,
    count(*) filter (where source = 'crm')     as crm_records,
    count(*) filter (where source = 'product') as product_records,
    count(*) filter (where source = 'billing') as billing_records,
    count(*) filter (where source = 'vendor')  as vendor_records,
    list(source_id order by source_id) filter (where source = 'crm') as crm_account_ids,
    max(cluster_domains)                        as cluster_domains
  from {{ source('resolution', 'entity_map') }} e
  join {{ ref('int_records') }} r using (record_id, source)
  group by 1
)
select k.company_key,
  coalesce(w.legal_name, n.name_raw) as name, w.legal_name, w.domain, w.employees, w.employees_source, w.employees_as_of,
  w.industry, w.hq_country, cr.region, w.annual_revenue_usd,
  h.parent_key, h.ultimate_parent_key, h.depth as hierarchy_depth,
  u.product_orgs, u.seats, u.spend_30d_usd, u.mrr_usd, u.first_signup,
  src.crm_records, src.product_records, src.billing_records, src.vendor_records, src.crm_account_ids,
  src.crm_records = 0 as missing_from_crm,
  coalesce(w.has_conflict, false) as has_conflict, coalesce(w.has_stale_attribute, false) as has_stale_attribute,
  src.cluster_domains > 1 as needs_review
from (select distinct company_key from {{ source('resolution', 'entity_map') }}) k
left join w using (company_key)
left join src using (company_key)
left join {{ source('resolution', 'company_hierarchy') }} h using (company_key)
left join {{ ref('fct_company_usage') }} u using (company_key)
left join {{ ref('country_region') }} cr on cr.iso = w.hq_country
left join (select e.company_key, any_value(r.name_raw) name_raw from {{ source('resolution', 'entity_map') }} e
           join {{ ref('int_records') }} r using (record_id) group by 1) n using (company_key)
