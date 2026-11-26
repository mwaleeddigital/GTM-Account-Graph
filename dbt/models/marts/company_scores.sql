-- Segment, territory, and ICP fit: the definitions GTM planning routes and reports on.
with c as (select * from {{ ref('dim_company') }}),
fam as (select ultimate_parent_key, sum(employees) as family_employees, count(*) as family_size
        from c group by 1),
ai as (select company_key, ai_use_case, confidence from {{ source('resolution', 'ai_attributes') }} where published)
select c.company_key, c.name,
  f.family_employees, f.family_size,
  case when c.employees is null then 'Unknown'
       when c.employees >= 1000 or f.family_employees >= 5000 then 'Enterprise'
       when c.employees >= 200 then 'Mid-market' else 'SMB' end                       as segment,
  coalesce(c.region, 'Unknown') || ' ' ||
  case when c.employees is null then 'Unknown'
       when c.employees >= 1000 or f.family_employees >= 5000 then 'Enterprise'
       when c.employees >= 200 then 'Mid-market' else 'SMB' end                       as territory,
  ai.ai_use_case, ai.confidence as ai_use_case_confidence,
  least(100, round(
      case c.industry when 'Software' then 25 when 'Financial Services' then 22 when 'Healthcare' then 18
                      when 'Professional Services' then 16 when 'Retail and E-commerce' then 14
                      when 'Media and Entertainment' then 12 when 'Education' then 10 else 8 end
    + least(30, 6 * ln(1 + coalesce(c.employees, 0)) / ln(10))
    + least(30, 10 * ln(1 + coalesce(c.spend_30d_usd, 0)) / ln(10) / 1.5)
    + case when ai.ai_use_case is not null and ai.ai_use_case <> 'none' then 15 else 0 end))   as icp_score
from c
left join fam f using (ultimate_parent_key)
left join ai using (company_key)
