package com.migapi.demo.config;

import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Contact;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.servers.Server;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.List;



@Configuration
public class OpenAPIConfiguration {

   @Bean
   public OpenAPI defineOpenApi() {
       Server server = new Server();
       server.setUrl("http://localhost:8080");
       server.setDescription("Development");

       Info information = new Info()
               .title("APIMIG")
               .version("1.0")
               .description("This API provides endpoints for interacting with the OpenID Federation Browser and other tools.\n\n" +
             "**Useful links:**\n" +
             "* [OpenID Federation Browser](https://github.com/italia/openid-federation-browser)\n" +
             "* [mig-t](https://github.com/stfbk/mig-t)");
       return new OpenAPI().info(information).servers(List.of(server));
   }
}