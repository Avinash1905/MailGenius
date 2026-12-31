import React, { useState } from "react";

export interface SearchBarProps {
  initialQuery?: string;
  onSearch: (query: string) => void;
}

export const SearchBar: React.FC<SearchBarProps> = ({ initialQuery = "", onSearch }) => {
  const [query, setQuery] = useState(initialQuery);

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    onSearch(query.trim());
  }

  return (
    <form role="search" aria-label="Search inbox" onSubmit={handleSubmit} className="search-bar">
      <input
        type="search"
        value={query}
        placeholder="Search messages, senders, or topics..."
        onChange={(e) => setQuery(e.target.value)}
      />
      <button type="submit">Search</button>
    </form>
  );
};
