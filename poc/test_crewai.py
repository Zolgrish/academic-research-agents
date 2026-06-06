from crewai import Agent, Task, Crew, LLM

# Dùng local LLM
llm = LLM(model="ollama/qwen3.5:9b", base_url="http://localhost:11434", api_key="ollama")

researcher = Agent(
    role="Research Assistant",
    goal="Find key information about a topic",
    backstory="You are a helpful research assistant.",
    llm=llm,
    verbose=True,
)

task = Task(
    description="Summarize the main ideas of Retrieval-Augmented Generation in 3 bullet points.",
    expected_output="3 concise bullet points",
    agent=researcher,
)

crew = Crew(agents=[researcher], tasks=[task])
result = crew.kickoff()
print("\n=== RESULT ===")
print(result)