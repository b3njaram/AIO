# Commercial Jobbi Music mobile preparation

The pinned upstream source already supports user-entered HTTPS server origins and remembered credentials. Both iOS and Android nevertheless default to the personal music.jobbisoft.com.mx domain. Do not distribute the personal build as the customer's default.

From AIO, with a prepared music instance:

    python3 scripts/prepare-mobile.py --source ~/jobbi-customers/customer1/sources/navidrome --output ~/jobbi-mobile/customer1 --origin https://music.customer-example.com

Replace the example with the customer's actual validated HTTPS origin. The tool exports only committed native source trees, replaces the personal default in production Swift/Kotlin code, gives the commercial edition a separate Android application ID and iOS bundle ID, and records a build manifest. It never edits the original repository or existing install. This is a candidate source configuration; same commercial app IDs across customers mean installations of this edition replace one another if signed by the same vendor. Do not use a separate build as a security boundary. A universal commercial app with explicit server selection and no personal defaults is a later release goal.

Review upstream workflow files for the supported Gradle/JDK/Android SDK and Xcode/XcodeGen versions. Android release builds need your controlled signing key and verified distribution. iOS requires a suitable Apple distribution program, valid certificates/provisioning and compatible bundle ID; an unsigned IPA or free-account sideload is not a lifetime commercial distribution method. CarPlay requires applicable entitlement approval. Do not share signing secrets or customer credentials. Do not advertise App Store or Google Play availability before approval.

Test both native builds on real devices: login against the customer's HTTPS origin, switch between two test server accounts, ensure cookies/downloads/favorites/history do not cross servers, verify offline cold start, playback/seek, Android Auto and CarPlay where eligible. Confirm public personal hostname is never contacted by a commercial default. Check update mechanism and disable personal release references before shipping. No APK or IPA is certified or signed by this change. The web client remains the initial supported option until tests pass.

## Owner decision

Official signing and app-store deployment are not planned. Native source remains optional; see CLIENTS.md for the supported browser and compatible third-party client plan. Do not promise unsigned APK/IPA installation or paid developer account services.


## Current Home-specific previews

The customer's Jobbi Home dashboard now checks public release metadata from the official `b3njaram/jobbi-music` repository and lists the Android APK, unsigned iPhone IPA, version numbers and SHA-256 checksums on the Music card. It refreshes every five minutes, chooses the newest complete successful native preview release, and does not fall back to old personal builds or expiring Actions artifacts. If either platform has not built, no incomplete release is advertised. No GitHub account or token is needed.

The upstream workflow uses separate Home preview identifiers and a placeholder HTTPS origin under the reserved `.invalid` domain. Customers enter their own approved private music HTTPS address. Android previews are debug-signed and can require reinstalling if the signing cache changes; iOS is unsigned and needs independent signing/provisioning. These are opt-in previews, not certified or production-signed native apps. The supported browser client is unchanged.

The 5.1 Home preview pairs Android 2.1.1 and iOS 1.3.2 with the corrected pinned Jobbi Music backend revision `b3b335ce46be42b0721aa72c262ced4b503adc6a`. It includes weekly blends, track provenance, updated social routes, and reviewed permanent music-file deletion for authenticated ordinary users. The appliance deploys its private storage worker automatically. Both preview clients use the same authenticated deletion API. Existing customer security patches remain enabled; existing appliances must use the reviewed upgrade procedure rather than overwriting their source trees or data. Preview signing and physical device acceptance remain unchanged.
