from langgraph.graph import MessagesState


class TribunalState(MessagesState):
    task: str
    worker_output: str
    inspector_critique: str
    judge_verdict: str          # "accept" | "retry" | "escalate"
    iterations: int
    max_iterations: int
    cycle_start: int            # index into messages where the current worker cycle began
    memory_context: str         # recalled past solutions, queried once on first worker entry
