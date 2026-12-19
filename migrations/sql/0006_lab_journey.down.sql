drop index if exists generations_sheet_idx;
alter table generations drop column if exists sheet;
alter table explorations drop constraint if exists explorations_step_check;
alter table explorations drop column if exists step;
