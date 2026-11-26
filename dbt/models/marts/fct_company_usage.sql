-- First-party usage and revenue rolled up to the company.
with e as (select record_id, company_key from {{ source('resolution', 'entity_map') }})
select e.company_key,
       count(distinct o.record_id)              as product_orgs,
       sum(o.seats)                             as seats,
       round(sum(o.spend_30d_usd), 2)           as spend_30d_usd,
       min(o.created_at)                        as first_signup,
       round(sum(b.mrr_usd), 2)                 as mrr_usd,
       count(distinct b.record_id)              as billing_customers
from e
left join {{ ref('stg_product_orgs') }} o on o.record_id = e.record_id
left join {{ ref('stg_billing_customers') }} b on b.record_id = e.record_id
group by 1
