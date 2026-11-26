-- Billing customers. Each has a hard link to the product org that pays.
with src as (
  select * from read_csv('{{ var("raw_dir") }}/billing_customers.csv', header = true, all_varchar = true)
)
select
  'billing:' || customer_id                                          as record_id,
  'billing'                                                          as source,
  customer_id                                                        as source_id,
  invoice_name                                                       as name_raw,
  {{ norm_name('invoice_name') }}                                    as name_norm,
  case when {{ free_mail("split_part(lower(billing_email), '@', 2)") }} then null
       else split_part(lower(billing_email), '@', 2) end             as domain,
  c.iso                                                              as country_iso,
  'product:' || org_id                                               as org_record_id,
  cast(mrr_usd as double)                                            as mrr_usd,
  current_date                                                       as as_of
from src
left join {{ ref('country_map') }} c on c.raw = src.country
