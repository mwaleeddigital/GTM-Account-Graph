-- Every source record in one shape: the input to entity resolution.
select record_id, source, source_id, name_raw, name_norm, domain, country_iso, as_of, cast(null as varchar) as link_record_id from {{ ref('stg_crm_accounts') }}
union all
select record_id, source, source_id, name_raw, name_norm, domain, country_iso, as_of, null from {{ ref('stg_product_orgs') }}
union all
select record_id, source, source_id, name_raw, name_norm, domain, country_iso, as_of, org_record_id from {{ ref('stg_billing_customers') }}
union all
select record_id, source, source_id, name_raw, name_norm, domain, country_iso, as_of, null from {{ ref('stg_vendor_firmographics') }}
