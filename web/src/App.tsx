import { useEffect, useState } from "react";
import { api, type Person } from "./api/client";

export function App() {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api
      .GET("/api/people")
      .then(({ data }) => (data ? setPeople(data) : setFailed(true)))
      .catch(() => setFailed(true));
  }, []);

  return (
    <main>
      <h1>Family Health Record</h1>
      {failed && <p role="alert">Records could not be loaded. This does not mean there are none.</p>}
      {!failed && !people && <p>Loading profiles</p>}
      <ul>
        {people?.map((person) => (
          <li key={person.id}>
            {person.name}, {person.relationship}
          </li>
        ))}
      </ul>
    </main>
  );
}
