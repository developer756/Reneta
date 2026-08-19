import ChatBox from "./ChatBox";

// Enzyme sessions have their own backend scope; this surface keeps their UI contract isolated too.
export default function EnzymeAgentChat({ initialInput, onFinalResult, autoRunRequest, ...props }) {
  return (
    <ChatBox
      {...props}
      workspaceTitle="Enzyme Engineering Agent"
      workspaceSubtitle="Research brief, protein sequence design, and protocol planning"
      inputPlaceholder="Continue from the sequence design brief, ask for a candidate strategy, or add a computational or experimental result to analyze"
      uploadsEnabled={false}
      initialInput={initialInput}
      autoSubmitInitialInput
      embedded
      assistantMessageLabel="Enzyme Engineering Agent"
      onFinalResult={onFinalResult}
      autoRunRequest={autoRunRequest}
    />
  );
}
