import { useBooks } from "./useBooks";

const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? "" : "s"}`;

export function BookList({ back, choose }: { back: () => void; choose: (id: string) => void }) {
  const { data: books, error } = useBooks();
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>Books</h1>
      {error && <p role="alert">{error.message}</p>}
      {books?.length === 0 && <p>There are no books yet: a PDF of 10 pages or more is one.</p>}
      <ul className="shelf">
        {books?.map((book) => (
          <li key={book.id}>
            <button onClick={() => choose(book.id)}>
              <strong>{book.name}</strong>
              <span>
                {count(book.pages, "page")}, {count(book.tunes, "tune")}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
