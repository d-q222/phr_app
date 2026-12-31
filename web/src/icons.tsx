const PATHS = {
  home: "M4 11 12 4l8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1Z",
  results: "M4 4v15a1 1 0 0 0 1 1h15M8 15l4-5 3 3 5-7",
  medicines: "M5.6 18.4a4.6 4.6 0 0 1 0-6.5l6.3-6.3a4.6 4.6 0 0 1 6.5 6.5l-6.3 6.3a4.6 4.6 0 0 1-6.5 0ZM8.8 8.800l6.5 6.5",
  visits: "M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1ZM4 11h16M8 3.500V8M16 3.500V8",
  records: "M4 7V5a1 1 0 0 1 1-1h4l2 3h8a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1Z",
  emergency: "M9 4h6v5h5v6h-5v5H9v-5H4V9h5Z",
  check: "M5 12.5 10 17.5 19 7",
  plus: "M12 5v14M5 12h14",
  back: "M15 5l-7 7 7 7",
  forward: "M9 5l7 7-7 7",
  print: "M7 9V4h10v5M7 17H5a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-2M7 14h10v6H7Z",
  close: "M6 6l12 12M18 6 6 18",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}
