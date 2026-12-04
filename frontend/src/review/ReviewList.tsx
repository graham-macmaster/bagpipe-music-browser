import { named, useProposals } from "./useProposals";

export function ReviewList({
  back,
  choose,
}: {
  back: () => void;
  choose: (proposal: number) => void;
}) {
  const { data, error } = useProposals();
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>To review</h1>
      {error && <p role="alert">{error.message}</p>}
      {data?.length === 0 && <p>Nothing is waiting to be reviewed.</p>}
      <ul className="cards">
        {data?.map((proposal) => (
          <li key={proposal.id}>
            <button onClick={() => choose(proposal.id)}>{named(proposal)}</button>
          </li>
        ))}
      </ul>
    </div>
  );
}
