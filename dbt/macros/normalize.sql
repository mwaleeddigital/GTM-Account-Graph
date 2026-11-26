{# Company-name and domain normalisation, used by every staging model so matching sees one convention. #}
{% macro norm_name(col) -%}
trim(regexp_replace(regexp_replace(regexp_replace(regexp_replace(lower(coalesce({{ col }}, '')),
  '\(old\)|\s-\s.*$', '', 'g'),                                   -- "(old)", " - ML team"
  '[^a-z0-9 ]', ' ', 'g'),                                         -- punctuation
  '\b(inc|llc|ltd|gmbh|corp|corporation|co|s a|plc|prod|dev|team)\b', ' ', 'g'),
  '\s+', ' ', 'g'))
{%- endmacro %}

{% macro norm_domain(col) -%}
nullif(regexp_replace(regexp_replace(regexp_replace(lower(trim(coalesce({{ col }}, ''))),
  '^https?://', ''), '^www\.', ''), '[/?#].*$', ''), '')
{%- endmacro %}

{% macro free_mail(col) -%}
{{ col }} in ('gmail.com', 'outlook.com', 'yahoo.com', 'hotmail.com', 'proton.me', 'icloud.com')
{%- endmacro %}
