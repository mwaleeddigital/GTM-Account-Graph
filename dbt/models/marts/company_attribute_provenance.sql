-- Survivorship, one row per company × attribute: the chosen value, its source and age, and what else was on offer.
-- Rule (from seeds/survivorship_rules.csv): fresh values beat stale ones, then source priority, then the newest.
with ranked as (
  select c.*, r.priority, r.max_age_days,
         date_diff('day', c.as_of, current_date) as age_days,
         date_diff('day', c.as_of, current_date) <= r.max_age_days as fresh,
         row_number() over (partition by c.company_key, c.attribute
                            order by (date_diff('day', c.as_of, current_date) <= r.max_age_days) desc, r.priority, c.as_of desc) as rn
  from {{ ref('int_attribute_candidates') }} c
  join {{ ref('survivorship_rules') }} r on r.attribute = c.attribute and r.source = c.source
),
stats as (
  select company_key, attribute, count(*) as candidates,
         -- names count as different only after normalising case and legal suffixes ("Inc" vs "Ltd" is not a conflict)
         count(distinct case when attribute = 'legal_name' then {{ norm_name('value') }} else value end) filter (where fresh) as distinct_fresh_values,
         max(try_cast(value as double)) filter (where fresh) / nullif(min(try_cast(value as double)) filter (where fresh), 0) as numeric_spread,
         list(struct_pack(value := value, source := source, as_of := as_of, fresh := fresh) order by rn) as alternatives
  from ranked group by 1, 2
)
select r.company_key, r.attribute, r.value, r.source, r.record_id, r.as_of, r.age_days, r.fresh,
       s.candidates, s.alternatives,
       case when r.attribute in ('employees', 'annual_revenue_usd') then coalesce(s.numeric_spread, 1) > 1.5
            else s.distinct_fresh_values > 1 end as conflict
from ranked r join stats s using (company_key, attribute)
where r.rn = 1
