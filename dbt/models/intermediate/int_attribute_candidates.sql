-- Every value any source offers for each canonical attribute, with where it came from and how old it is.
with e as (select record_id, company_key from {{ source('resolution', 'entity_map') }}),
cands as (
  select 'legal_name' attribute, name_raw value, source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
  union all select 'legal_name', name_raw, source, record_id, as_of from {{ ref('stg_billing_customers') }}
  union all select 'legal_name', name_raw, source, record_id, as_of from {{ ref('stg_crm_accounts') }}
  union all select 'domain', domain, source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
  union all select 'domain', domain, source, record_id, as_of from {{ ref('stg_crm_accounts') }}
  union all select 'domain', domain, source, record_id, as_of from {{ ref('stg_billing_customers') }}
  union all select 'domain', domain, source, record_id, as_of from {{ ref('stg_product_orgs') }}
  union all select 'employees', cast(employees as varchar), source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
  union all select 'employees', cast(employees as varchar), source, record_id, as_of from {{ ref('stg_crm_accounts') }}
  union all select 'industry', industry, source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
  union all select 'industry', industry, source, record_id, as_of from {{ ref('stg_crm_accounts') }}
  union all select 'hq_country', country_iso, source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
  union all select 'hq_country', country_iso, source, record_id, as_of from {{ ref('stg_billing_customers') }}
  union all select 'hq_country', country_iso, source, record_id, as_of from {{ ref('stg_crm_accounts') }}
  union all select 'annual_revenue_usd', cast(annual_revenue_usd as varchar), source, record_id, as_of from {{ ref('stg_vendor_firmographics') }}
)
select e.company_key, c.attribute, c.value, c.source, c.record_id, c.as_of
from cands c join e using (record_id)
where c.value is not null and c.value <> ''
