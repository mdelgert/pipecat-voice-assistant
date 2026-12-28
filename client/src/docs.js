// Starts Swagger UI on /docs. A file of its own: the content security policy refuses
// inline scripts. The address is relative, so a path prefix is kept.
SwaggerUIBundle({
  url: "openapi.json",
  dom_id: "#swagger-ui",
  deepLinking: true,
  validatorUrl: null, // no badge from validator.swagger.io
});
