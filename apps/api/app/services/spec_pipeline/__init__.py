"""Staged, data-driven spec-generation pipeline (atlas #424 / #425).

`SpecWriterEngine.execute()` delegates here when ``SPEC_PIPELINE_ENABLED`` is set: the monolithic
draft→lint→persist→structure body becomes an ordered list of registered :class:`SpecStage` steps
run over one :class:`SpecContext`. The built-in ``atlas-default`` pipeline reproduces the legacy
order exactly, so turning the flag on is behavior-identical.

See :func:`app.services.spec_pipeline.driver.run_pipeline`.
"""
