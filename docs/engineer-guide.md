# Engineer guide

Engineers can do everything in the [user guide](user-guide.md), and also look after vehicles, manuals and fault records.

## Add a vehicle

1. On the vehicle list, press **Add vehicle**.
2. Enter the make, model and type. Pick a type from the list or write your own.
3. Add a picture if you have one (JPG, PNG or WebP). Pictures with a transparent background look best.
4. Use **Notes** for facts the assistant should always know, such as *Left track replaced in May*. Notes are sent with
   every question about this vehicle.

To try the app out, press **Add sample vehicles** on the same page. It adds a motorcycle, a car, a truck, a grader and a
forklift with public-domain US Army manuals.

## Add manuals

Open the vehicle, press **Manage**, then choose one or more files under **Manuals**.

![Managing a vehicle](images/manage-vehicle.webp)

- PDF, Markdown and text files work, up to 100 MB together.
- Indexing runs in the background. A 270-page manual took 15 to 30 seconds in our tests; small servers take longer.
- Add several manuals per vehicle: owner, service, parts, wiring.
- Only upload manuals you have the right to use.

| Message | What to do |
| --- | --- |
| *No readable text found* | The PDF is a scan. Run text recognition (OCR) on it, then upload it again |
| *24 of 273 pages have no readable text* | Usually blank pages or drawings. The rest can be searched |
| *Password protected* | Remove the password, then upload it again |
| *The download failed* | A sample manual could not be fetched. Delete it and upload the file yourself |

Diagrams themselves are not searched, only the words around them. People still see them, because the page is shown.

## Add fault records

Write down fixes that worked. Under **Fault records**, press **Add a fault record** and fill in the system, part,
symptom, what to inspect and what fixes it. Word the symptom the way an operator would say it: that is what people
search for.

A record cannot be edited. To correct one, delete it and add it again.

## Delete

Deleting a vehicle also deletes its manuals and fault records. This cannot be undone.

If you replace the SY35U's picture, its clickable areas go too, because they belong to the old picture. The faults are
still listed.
