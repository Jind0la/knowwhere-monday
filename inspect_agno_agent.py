import inspect
from agno.agent import Agent

def main():
    print("Inspect Agno Agent class:")
    sig = inspect.signature(Agent.__init__)
    for name, param in sig.parameters.items():
        print(f"- {name}: {param.default}")

    print("\nCheck for 'show_tool_calls' in args:")
    if 'show_tool_calls' in sig.parameters:
        print("YES, 'show_tool_calls' is a valid argument.")
    else:
        print("NO, 'show_tool_calls' is NOT found.")
        # Check for alternatives
        print("\nPossible alternatives:")
        for name in sig.parameters:
            if 'tool' in name or 'debug' in name or 'show' in name:
                print(f"- {name}")

if __name__ == "__main__":
    main()
