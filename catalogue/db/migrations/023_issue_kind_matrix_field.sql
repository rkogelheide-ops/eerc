-- 023_issue_kind_matrix_field.sql - catalogue numbers read from the matrix field (#131)
--
-- Schema only. A Gramophone-family value of catalogue-number shape in a matrix field
-- ("4-32247") is kept as an extra record_issue row of kind 'matrix_field' (spec
-- docs/superpowers/specs/2026-12-20-keys-gramophone-design.md). Backward compatible: the
-- existing kinds stay valid.

alter table record_issue drop constraint record_issue_kind_check;
alter table record_issue add constraint record_issue_kind_check
  check (kind in ('disc', 'side', 'matrix_field'));
