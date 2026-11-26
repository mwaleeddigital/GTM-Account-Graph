-- Guard against a bad vendor load: a canonical headcount of zero or negative is never valid.
select company_key from {{ ref('dim_company') }} where employees <= 0
