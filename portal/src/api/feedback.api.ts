import { createResource } from "frappe-ui";

const ENDPOINTS = {
  myFeedback: "frappoint.frappoint.api.feedback.get_my_feedback",
  submit: "frappoint.frappoint.api.feedback.submit_appointment_feedback",
  serviceReviews: "frappoint.frappoint.api.feedback.get_service_reviews",
  providerRating: "frappoint.frappoint.api.feedback.get_provider_rating",
};

export interface FeedbackSummary {
  overall: number;
  provider: number;
  treatment: number;
  comments: string;
  publish_consent: number;
  review_status: string;
  submitted_on: string;
}

export interface PublishedRating {
  enabled: boolean;
  average?: number | null;
  count?: number;
  reviews?: { name: string; rating: number; comment: string; month: string }[];
}

export interface FeedbackInput {
  overall: number;
  provider?: number;
  treatment?: number;
  comments?: string;
  publish_consent?: boolean;
  display_name?: string;
}

function call(url: string, params: Record<string, any>, method = "GET") {
  return createResource({ url, method, makeParams: () => params }).fetch();
}

export function getMyFeedback(
  appointment: string
): Promise<FeedbackSummary | null> {
  return call(ENDPOINTS.myFeedback, { appointment });
}

export function submitAppointmentFeedback(
  appointment: string,
  input: FeedbackInput
): Promise<FeedbackSummary> {
  return call(
    ENDPOINTS.submit,
    { appointment, ...input, publish_consent: input.publish_consent ? 1 : 0 },
    "POST"
  );
}

export function getServiceReviews(
  serviceType: string
): Promise<PublishedRating> {
  return call(ENDPOINTS.serviceReviews, { service_type: serviceType });
}

export function getProviderRating(provider: string): Promise<PublishedRating> {
  return call(ENDPOINTS.providerRating, { provider });
}
