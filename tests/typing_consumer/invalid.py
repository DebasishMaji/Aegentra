from aegentra import Runtime


def invalid(runtime: Runtime) -> None:
    runtime.inspect("refund-42")
