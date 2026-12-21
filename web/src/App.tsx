import type { RouteObject } from "react-router";

import { SignIn, SignUp } from "./pages/Auth";
import { Builder } from "./pages/Builder";
import { DataPage } from "./pages/Data";
import { FindingsPage, TranscriptPage } from "./pages/Findings";
import { InterviewPage } from "./pages/Interview";
import { Participants } from "./pages/Participants";
import { PayoutsPage } from "./pages/Payouts";
import { Status } from "./pages/Status";
import { Studies } from "./pages/Studies";
import { StudyLayout } from "./pages/Study";
import { Home, SignedIn } from "./session";

export const routes: RouteObject[] = [
  { path: "/", element: <Home /> },
  { path: "/sign-in", element: <SignIn /> },
  { path: "/sign-up", element: <SignUp /> },
  { path: "/status", element: <Status /> },
  // Participants: no account, the link is the key.
  { path: "/i/:token", element: <InterviewPage /> },
  {
    path: "/o/:orgId",
    element: <SignedIn />,
    children: [
      { index: true, element: <Studies /> },
      { path: "data", element: <DataPage /> },
      {
        path: "studies/:studyId",
        element: <StudyLayout />,
        children: [
          { index: true, element: <Builder /> },
          { path: "participants", element: <Participants /> },
          { path: "findings", element: <FindingsPage /> },
          { path: "payouts", element: <PayoutsPage /> },
          { path: "interviews/:interviewId", element: <TranscriptPage /> },
        ],
      },
    ],
  },
  {
    path: "*",
    element: <main className="narrow">This page does not exist.</main>,
  },
];
