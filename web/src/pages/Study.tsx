import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useParams } from "react-router";

import { api, must } from "../api/client";
import { STATUS_LABEL } from "./Studies";

export function useStudyIds() {
  const { orgId = "", studyId = "" } = useParams();
  return { orgId, studyId, path: { org_id: orgId, study_id: studyId } };
}

export function useStudy() {
  const { orgId, studyId, path } = useStudyIds();
  return useQuery({
    queryKey: ["study", orgId, studyId],
    queryFn: () =>
      must(
        api.GET("/api/v1/orgs/{org_id}/studies/{study_id}", {
          params: { path },
        }),
      ),
  });
}

export function StudyLayout() {
  const { orgId, studyId } = useStudyIds();
  const study = useStudy();
  const base = `/o/${orgId}/studies/${studyId}`;

  if (study.isPending) return <p>Loading…</p>;
  if (study.isError) return <p role="alert">{study.error.message}</p>;
  return (
    <>
      <p className="crumbs">
        <Link to={`/o/${orgId}`}>Studies</Link>
      </p>
      <div className="title-row">
        <h1>{study.data.title}</h1>
        <span className={`pill ${study.data.status}`}>{STATUS_LABEL[study.data.status]}</span>
        {study.data.version !== null && <span className="muted">Version {study.data.version}</span>}
      </div>
      <nav className="tabs" aria-label="Study sections">
        <NavLink to={base} end>
          Questions
        </NavLink>
        <NavLink to={`${base}/participants`}>Participants</NavLink>
        <NavLink to={`${base}/findings`}>Findings</NavLink>
        <NavLink to={`${base}/payouts`}>Payouts</NavLink>
      </nav>
      <Outlet />
    </>
  );
}
