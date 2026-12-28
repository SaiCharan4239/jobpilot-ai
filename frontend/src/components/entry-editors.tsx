"use client";

/** Editors for the lists that a profile and a resume have in common. */

import { Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import type { Certification, Education, Experience, Project, SkillGroup } from "@/lib/api";
import { TagInput } from "./tag-input";
import { Button } from "./ui/button";
import { Check, Field, Input, Textarea } from "./ui/fields";

type Editor<T> = { items: T[]; onChange: (items: T[]) => void };

function Entries<T>({
  items,
  onChange,
  blank,
  noun,
  children,
}: Editor<T> & {
  blank: T;
  noun: string;
  children: (item: T, set: (change: Partial<T>) => void, index: number) => ReactNode;
}) {
  return (
    <div className="grid gap-4">
      {items.map((item, index) => (
        <fieldset key={index} className="rounded-lg border bg-card p-4 sm:p-5">
          <legend className="sr-only">
            {noun} {index + 1}
          </legend>
          <div className="grid gap-4 sm:grid-cols-2">
            {children(
              item,
              (change) => onChange(items.map((x, i) => (i === index ? { ...x, ...change } : x))),
              index,
            )}
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="mt-3 -ml-2 text-muted-foreground"
            onClick={() => onChange(items.filter((_, i) => i !== index))}
          >
            <Trash2 /> Remove {noun}
          </Button>
        </fieldset>
      ))}
      <Button
        variant="outline"
        className="justify-self-start"
        onClick={() => onChange([...items, { ...blank }])}
      >
        <Plus /> Add {noun}
      </Button>
    </div>
  );
}

function Text({
  label,
  path,
  value,
  onChange,
  placeholder,
  className,
}: {
  label: string;
  path: string;
  value: string | null;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
}) {
  return (
    <Field label={label} path={path} className={className}>
      {(props) => (
        <Input
          {...props}
          value={value ?? ""}
          placeholder={placeholder}
          maxLength={500}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </Field>
  );
}

export function LinesField({
  label,
  path,
  items,
  onChange,
}: Editor<string> & { label: string; path: string }) {
  return (
    <Field label={label} path={path} hint="One per line" className="sm:col-span-2">
      {(props) => (
        <Textarea
          {...props}
          value={items.join("\n")}
          rows={Math.min(12, Math.max(3, items.length + 1))}
          onChange={(e) => onChange(e.target.value ? e.target.value.split("\n") : [])}
        />
      )}
    </Field>
  );
}

export function ExperienceEditor(props: Editor<Experience>) {
  const blank: Experience = {
    company: null,
    title: null,
    team: null,
    location: null,
    start_date: null,
    end_date: null,
    is_current: false,
    highlights: [],
  };
  return (
    <Entries {...props} blank={blank} noun="job">
      {(job, set, i) => (
        <>
          <Text label="Job title" path={`experience.${i}.title`} value={job.title} onChange={(title) => set({ title })} />
          <Text label="Employer" path={`experience.${i}.company`} value={job.company} onChange={(company) => set({ company })} />
          <Text label="Start" path={`experience.${i}.start_date`} placeholder="Mar 2021" value={job.start_date} onChange={(start_date) => set({ start_date })} />
          <Text label="End" path={`experience.${i}.end_date`} placeholder="Feb 2024 or Present" value={job.end_date} onChange={(end_date) => set({ end_date })} />
          <Text label="Location" path={`experience.${i}.location`} value={job.location} onChange={(location) => set({ location })} />
          <Text label="Team or client" path={`experience.${i}.team`} value={job.team} onChange={(team) => set({ team })} />
          <div className="self-end">
            <Check label="I work here now" checked={job.is_current} onChange={(e) => set({ is_current: e.target.checked })} />
          </div>
          <LinesField label="Responsibilities and achievements" path={`experience.${i}.highlights`} items={job.highlights} onChange={(highlights) => set({ highlights })} />
        </>
      )}
    </Entries>
  );
}

export function SkillGroupsEditor(props: Editor<SkillGroup>) {
  return (
    <Entries {...props} blank={{ name: null, skills: [] }} noun="skill group">
      {(group, set, i) => (
        <>
          <Text label="Group" path={`skill_groups.${i}.name`} placeholder="Cloud" value={group.name} onChange={(name) => set({ name })} className="sm:col-span-2" />
          <Field label="Skills" path={`skill_groups.${i}.skills`} hint="Press Enter after each one" className="sm:col-span-2">
            {(p) => <TagInput {...p} values={group.skills} onChange={(skills) => set({ skills })} />}
          </Field>
        </>
      )}
    </Entries>
  );
}

export function EducationEditor(props: Editor<Education>) {
  const blank: Education = {
    institution: null,
    degree: null,
    specialization: null,
    start_date: null,
    end_date: null,
    grade: null,
    achievements: [],
  };
  return (
    <Entries {...props} blank={blank} noun="education">
      {(school, set, i) => (
        <>
          <Text label="Degree or qualification" path={`education.${i}.degree`} value={school.degree} onChange={(degree) => set({ degree })} />
          <Text label="Specialization" path={`education.${i}.specialization`} value={school.specialization} onChange={(specialization) => set({ specialization })} />
          <Text label="University or school" path={`education.${i}.institution`} value={school.institution} onChange={(institution) => set({ institution })} />
          <Text label="Grade" path={`education.${i}.grade`} value={school.grade} onChange={(grade) => set({ grade })} />
          <Text label="Start" path={`education.${i}.start_date`} placeholder="2016" value={school.start_date} onChange={(start_date) => set({ start_date })} />
          <Text label="Graduation" path={`education.${i}.end_date`} placeholder="2020" value={school.end_date} onChange={(end_date) => set({ end_date })} />
          <LinesField label="Academic achievements" path={`education.${i}.achievements`} items={school.achievements} onChange={(achievements) => set({ achievements })} />
        </>
      )}
    </Entries>
  );
}

export function ProjectsEditor(props: Editor<Project>) {
  return (
    <Entries {...props} blank={{ name: "", description: null, technologies: [], url: null }} noun="project">
      {(project, set, i) => (
        <>
          <Text label="Name" path={`projects.${i}.name`} value={project.name} onChange={(name) => set({ name })} />
          <Text label="Link" path={`projects.${i}.url`} value={project.url} onChange={(url) => set({ url })} />
          <Field label="Description" path={`projects.${i}.description`} className="sm:col-span-2">
            {(p) => (
              <Textarea {...p} maxLength={5000} value={project.description ?? ""} onChange={(e) => set({ description: e.target.value })} />
            )}
          </Field>
          <Field label="Tools used" path={`projects.${i}.technologies`} hint="Press Enter after each one" className="sm:col-span-2">
            {(p) => <TagInput {...p} values={project.technologies} onChange={(technologies) => set({ technologies })} />}
          </Field>
        </>
      )}
    </Entries>
  );
}

export function CertificationsEditor(props: Editor<Certification>) {
  return (
    <Entries {...props} blank={{ name: "", issuer: null, date: null }} noun="certification">
      {(cert, set, i) => (
        <>
          <Text label="Name" path={`certifications.${i}.name`} className="sm:col-span-2" value={cert.name} onChange={(name) => set({ name })} />
          <Text label="Issued by" path={`certifications.${i}.issuer`} value={cert.issuer} onChange={(issuer) => set({ issuer })} />
          <Text label="Date" path={`certifications.${i}.date`} value={cert.date} onChange={(date) => set({ date })} />
        </>
      )}
    </Entries>
  );
}
