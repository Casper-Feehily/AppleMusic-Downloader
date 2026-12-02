"use client";

import { useState, useRef, type KeyboardEvent } from "react";

interface TagInputProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}

export function parseTags(value: string): string[] {
  return value
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function TagInput({ id, value, onChange, placeholder }: TagInputProps) {
  const tags = parseTags(value);
  const [input, setInput] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const add = (tag: string) => {
    const trimmed = tag.trim();
    if (!trimmed) return;
    if (tags.includes(trimmed)) {
      setInput("");
      return;
    }
    onChange([...tags, trimmed].join("\n"));
    setInput("");
  };

  const remove = (index: number) => {
    const next = tags.filter((_, i) => i !== index);
    onChange(next.join("\n"));
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      add(input);
    } else if (e.key === "Backspace" && input === "" && tags.length > 0) {
      remove(tags.length - 1);
    }
  };

  const handleContainerClick = () => {
    inputRef.current?.focus();
  };

  // 失去焦点时提交当前输入（点击 Submit 按钮时也会触发）
  const handleBlur = () => {
    add(input);
  };

  return (
    <div
      className="input download-links flex cursor-text flex-wrap content-start items-start gap-1.5"
      onClick={handleContainerClick}
    >
      {tags.map((tag, i) => (
        <span
          key={`${tag}-${i}`}
          className="inline-flex min-w-0 max-w-full items-center gap-1 rounded-md bg-[var(--accent-soft)] px-2 py-1 text-xs text-[var(--accent)]"
        >
          <span className="truncate" title={tag}>{tag}</span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              remove(i);
            }}
            className="ml-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full transition-colors hover:bg-white/10 hover:text-foreground"
            style={{ color: "var(--text-muted)" }}
          >
            <svg width="8" height="8" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </span>
      ))}
      <input
        id={id}
        ref={inputRef}
        className="min-w-[120px] flex-1 bg-transparent py-0.5 text-[12.5px] outline-none placeholder:text-[var(--text-muted)]"
        style={{ color: "var(--foreground)" }}
        placeholder={tags.length === 0 ? placeholder : ""}
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={handleBlur}
        onPaste={(event) => {
          const pasted = event.clipboardData.getData("text");
          if (!pasted.includes("\n")) return;
          event.preventDefault();
          onChange([...new Set([...tags, ...parseTags(pasted)])].join("\n"));
        }}
      />
    </div>
  );
}
