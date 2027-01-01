-- Synthetic CI fixture only. Apply under the independently verified target lock.
GRANT SELECT, INSERT ON TABLE public.qb_ci_revision_probe TO qb_test_product_runtime;
GRANT UPDATE (probe_value) ON TABLE public.qb_ci_revision_probe TO qb_test_product_runtime;
