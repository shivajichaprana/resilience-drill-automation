# Drill declaration example

`nonproduction.tfvars.json` contains two synthetic definitions and eight declared
target aliases, split evenly between sandbox and staging for `example-api`.
One drill is requested for proposal review. None is executed.

Each definition contains exactly the documented fields: service, environment,
kind, explicit target aliases, integer duration in seconds, a hypothesis, and
abort/rollback references. Supported kinds are `latency`,
`dependency_unavailable`, and `instance_unavailable`. References identify
procedures to review; they are not executable commands or connected monitors.

The Terraform input contract uses ordinary object conversion, which may coerce
compatible values or discard extra attributes. Review source files as well as
plan output. An accepted declaration is not evidence that live targets, health
checks, rollback procedures, or a valid operational authorization exist.

The catalog also supplies bounded `fault_parameters` and policies resolving each
abort reference. Its default plan has no observations and therefore requires a
stop. `healthy-observations.tfvars.json` is a separate synthetic snapshot overlay
with an explicit evaluation time. Both are local review fixtures; neither starts
an experiment or establishes a live monitor connection.
