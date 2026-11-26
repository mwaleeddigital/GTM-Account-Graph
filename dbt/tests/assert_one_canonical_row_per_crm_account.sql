-- Every Salesforce account must belong to exactly one canonical company.
select record_id from {{ source('resolution', 'entity_map') }} where source = 'crm' group by 1 having count(distinct company_key) <> 1
