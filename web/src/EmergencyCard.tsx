import { useCallback, useState } from "react";
import { api, send, type Person } from "./api/client";
import { Icon } from "./icons";
import { Report } from "./Report";
import { hrefFor } from "./route";
import { Dialog, Load, useLoad } from "./ui";

export function EmergencyCard({ person }: { person: Person }) {
  const [isOpen, setIsOpen] = useState(false);
  return (
    <>
      <button className="emergency" onClick={() => setIsOpen(true)}>
        <Icon name="emergency" />
        Emergency card
      </button>
      {isOpen && (
        <Dialog title={`Emergency card for ${person.name}`} onClose={() => setIsOpen(false)}>
          <Card person={person} onClose={() => setIsOpen(false)} />
        </Dialog>
      )}
    </>
  );
}

function Card({ person, onClose }: { person: Person; onClose: () => void }) {
  const load = useCallback(() => send(api.GET("/api/people/{person_id}/emergency-snapshot", { params: { path: { person_id: person.id } }, parseAs: "text" })), [person.id]);
  const card = useLoad(load);
  return (
    <>
      <p className="urgent">In an emergency, call your local emergency number now.</p>
      <Load from={card} what="The emergency card">
        {(text) => <Report>{text}</Report>}
      </Load>
      <div className="dialog-buttons">
        <button className="primary" onClick={onClose}>
          Close
        </button>
        <a className="button" href={hrefFor(person.id, "emergency-snapshot")} onClick={onClose}>
          Open as a page to print
        </a>
      </div>
    </>
  );
}
