/** Leave the app for another site. Its own module so that tests can stand in. */
export const leaveFor = (url: string) => window.location.assign(url);
