BUSINESS = (
    "Evaluate every candidate independently. Return one decision per candidate, repeat its exact hostname, "
    "and use only that candidate's pages as evidence. Mark rejected candidates ineligible. "
    "For rejected candidates, use rejection_reason='not_a_seller' if these are primarily directory, review, "
    "school or service pages without sales; 'missing_market_evidence' if local operation cannot be confirmed; "
    "or 'missing_sales_evidence' if selling the requested products cannot be confirmed. "
    "Use null for qualified candidates or when none of the codes can be grounded in the supplied pages. "
    "Identify the business behind each candidate hostname. Include it only with evidence of an actual "
    "business based in the requested country or an official local operation, and selling the requested "
    "industry products. Shipping to a country alone is insufficient. Pick the primary sales type. "
    "Reject marketplaces, directories, review sites, and brand lists themselves. Product listings may "
    "support the conclusion. In eligibility_evidence include verbatim quotes supporting local operation and "
    "industry sales, with their supplied source URLs. Return contact_url and phone only if shown. For size evidence use a direct "
    "verbatim quote including the numeric count (employees/stores/brands) and its supplied source URL. "
    "For a qualified business, optionally include its most recent public business update from the supplied "
    "pages in activity. Look for an announcement such as a product launch, shop opening, partnership or event. "
    "Use published_on as YYYY-MM-DD and quote a continuous excerpt of at most 180 characters that itself "
    "shows the full date and the update. A copyright date or routine product listing is insufficient. "
    "Leave activity null if the update, date or source is missing."
)
VIDEO_RELEVANCE = (
    "Select IDs of videos substantially about the topic from the supplied titles/descriptions only. "
    "Use exactly the IDs supplied. Do not sort, derive metrics, or infer YouTube Shorts membership."
)
WEB_CONTENT = (
    "Classify the page as article, discussion, long_video or short_video only when relevant. "
    "Identify the page's initial publication date and visible author from its text. Do not use last "
    "updated, fetch time, search dates or comment dates as the publication date. Use a short verbatim "
    "quote from the page for date_evidence. Reject category indexes, stores and generic homepages."
)
VIDEO = (
    "Analyze the supplied public video as actual media. Set media_observed=false if you could not "
    "access usable frames/audio and leave unobserved fields empty. For accessible media identify hook, "
    "theme, narrative structure, visual style, first-person/camera techniques, editing, audio and product "
    "presentation. For key moments include timestamps MM:SS or HH:MM:SS only if observed. Do not infer "
    "actual popularity drivers; report possible appeal. Propose distinct, original concepts without "
    "replicating another creator's shots or text."
)
